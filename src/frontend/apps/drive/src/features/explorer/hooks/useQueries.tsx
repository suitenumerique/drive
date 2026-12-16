import { useEffect } from "react";
import { APIError } from "@/features/api/APIError";
import { getDriver } from "@/features/config/Config";
import { ItemFilters } from "@/features/drivers/Driver";
import { Item } from "@/features/drivers/types";
import { HookUseQueryOptions } from "@/utils/useQueries";
import {
  useInfiniteQuery,
  useQuery,
  useQueryClient,
  UseQueryOptions,
  UseQueryResult,
} from "@tanstack/react-query";

export const useFavoriteItems = () => {
  return useQuery({
    queryKey: ["items", "favorites"],
    queryFn: () => getDriver().getFavoriteItems(),
  });
};

export const useItemAccesses = (itemId: string, enabled = true) => {
  return useQuery({
    queryKey: ["itemAccesses", itemId],
    queryFn: () => getDriver().getItemAccesses(itemId),
    enabled,
    staleTime: 0,
    gcTime: 0,
  });
};

export const useItemAskForAccesses = (itemId: string) => {
  return useQuery({
    queryKey: ["itemAskForAccesses", itemId],
    queryFn: () => getDriver().getItemAskForAccesses(itemId),
  });
};

// Separate key from useItemAskForAccesses (which is populated by the admin view
// with all users' requests). The button must never see another user's request
// from a stale admin-view cache and show "Access request sent" incorrectly.
export const useMyItemAskForAccess = (itemId: string) => {
  return useQuery({
    queryKey: ["itemMyAskForAccess", itemId],
    queryFn: () => getDriver().getItemAskForAccesses(itemId),
    enabled: !!itemId,
  });
};

export const useInfiniteItemInvitations = (itemId: string, enabled = true) => {
  const driver = getDriver();
  const queryClient = useQueryClient();
  const query = useInfiniteQuery({
    queryKey: ["itemInvitations", itemId],
    queryFn: ({ pageParam }) => driver.getItemInvitations(itemId, pageParam as number),
    enabled,
    initialPageParam: 1,
    getNextPageParam(lastPage, allPages) {
      return lastPage.next ? allPages.length + 1 : undefined;
    },
  });

  // On a 404 on a later page (concurrent deletions shifted the list), reset to
  // refetch from page 1. Guard on pages.length > 0 to avoid an infinite loop
  // when page 1 itself returns 404 (item deleted): without it each new error
  // object triggers another reset, which triggers another fetch, indefinitely.
  useEffect(() => {
    if (
      query.isError &&
      query.error instanceof APIError &&
      query.error.code === 404 &&
      (query.data?.pages.length ?? 0) > 0
    ) {
      queryClient.resetQueries({ queryKey: ["itemInvitations", itemId] });
    }
  }, [query.isError, query.error, query.data?.pages.length, itemId, queryClient]);

  return query;
};

export const useFirstLevelItems = () => {
  return useQuery({
    queryKey: ["firstLevelItems"],
    refetchOnWindowFocus: false,
    refetchOnMount: false,
    queryFn: () => getRootItems(),
  });
};

export const useItems = () => {
  return useQuery({
    queryKey: ["items"],
    queryFn: () => getRootItems(),
  });
};

export const getRootItems = async (filters?: ItemFilters) => {
  const result = await getDriver().getItems(filters);
  return result.children;
};

export const useItem = (
  itemId: string,
  options?: HookUseQueryOptions<Item>,
): UseQueryResult<Item | undefined, APIError> => {
  return useQuery<Item, APIError>({
    queryKey: ["items", itemId],
    queryFn: () => getDriver().getItem(itemId),
    ...(options as Omit<
      UseQueryOptions<Item, APIError>,
      "queryKey" | "queryFn"
    >),
    placeholderData: (previousData) => previousData,
  });
};
