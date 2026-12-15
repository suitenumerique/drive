import { createSHA256 } from "hash-wasm";
import { APIError, errorToCode } from "@/features/api/APIError";
import { fetchAPI } from "@/features/api/fetchApi";
import {
  Driver,
  Entitlements,
  ItemFilters,
  UserFilters,
  PaginatedChildrenResult,
} from "../Driver";
import {
  DTODeleteInvitation,
  DTOCreateInvitation,
  DTOUpdateInvitation,
} from "../DTOs/InvitationDTO";
import {
  DTOBatchShare,
  DTOCreateAccess,
  DTOUpdateLinkConfiguration,
} from "../DTOs/AccessesDTO";
import { DTOUpdateAccess } from "../DTOs/AccessesDTO";
import {
  Access,
  ApiConfig,
  APIList,
  Invitation,
  Item,
  ItemBreadcrumb,
  ItemDeletionInfo,
  ItemType,
  User,
  UserLight,
  VersionUploadPolicy,
  WopiInfo,
} from "../types";
import { DTODeleteAccess } from "../DTOs/AccessesDTO";
import { convertFiltersToQueryParams } from "@/features/explorer/components/filters/filterUtils";

// Keep in sync with DELETION_INFO_MAX_IDS in the backend.
const DELETION_INFO_MAX_IDS = 100;

export class StandardDriver extends Driver {
  async getConfig(): Promise<ApiConfig> {
    const response = await fetchAPI(`config/`);
    const data = await response.json();
    return data;
  }

  async getItems(filters: ItemFilters = {}): Promise<PaginatedChildrenResult> {
    const params = {
      page: 1,
      page_size: 100,
      ...(filters ? convertFiltersToQueryParams(filters) : {}),
    };
    const response = await fetchAPI(`items/`, {
      params,
    });
    const data = await response.json();
    return {
      children: jsonToItems(data.results),
      pagination: {
        currentPage: filters.page ?? 1,
        totalCount: data.count,
        hasMore: data.next !== null,
      },
    };
  }

  async getItemBreadcrumb(id: string): Promise<ItemBreadcrumb[]> {
    const response = await fetchAPI(`items/${id}/breadcrumb/`);
    const data = await response.json();
    return data;
  }

  async searchItems(filters?: ItemFilters): Promise<Item[]> {
    const response = await fetchAPI(`items/search/`, {
      params: convertFiltersToQueryParams(filters ?? {}),
    });
    const data = await response.json();
    return jsonToItems(data.results);
  }

  async getTrashItems(filters?: ItemFilters): Promise<Item[]> {
    const response = await fetchAPI(`items/trashbin/`, {
      params: { ...convertFiltersToQueryParams(filters ?? {}), page_size: 200 },
    });
    const data = await response.json();
    return jsonToItems(data.results);
  }

  async getItem(
    id: string,
    options?: { redirectOn40x?: boolean },
  ): Promise<Item> {
    const response = await fetchAPI(`items/${id}/`, undefined, options);
    const data = await response.json();
    return jsonToItem(data);
  }

  async updateItem(item: Partial<Item>): Promise<Item> {
    const response = await fetchAPI(`items/${item.id}/`, {
      method: "PATCH",
      body: JSON.stringify(item),
    });
    const data = await response.json();
    return jsonToItem(data);
  }

  async updateItemRestriction(payload: {
    id: string;
    is_restricted: boolean;
  }): Promise<Item> {
    const response = await fetchAPI(
      `items/${payload.id}/restrict/`,
      { method: payload.is_restricted ? "POST" : "DELETE" },
      // A rejected restriction should leave the share modal open for retry.
      { redirectOn40x: false },
    );
    const data = await response.json();
    return jsonToItem(data);
  }

  async restoreItems(ids: string[]): Promise<void> {
    for (const id of ids) {
      await fetchAPI(`items/${id}/restore/`, {
        method: "POST",
      });
    }
  }

  async getUsers(filters?: UserFilters): Promise<User[]> {
    const response = await fetchAPI(`users/`, {
      params: filters,
    });
    const data = await response.json();
    return data;
  }

  async getContacts(filters?: UserFilters): Promise<UserLight[]> {
    const response = await fetchAPI(`users/contacts/`, {
      params: filters,
    });
    const data = await response.json();
    return data;
  }

  async updateUser(payload: Partial<User> & { id: string }): Promise<User> {
    const response = await fetchAPI(`users/${payload.id}/`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    });
    const data = await response.json();
    return data;
  }

  async getChildren(
    id: string,
    filters?: ItemFilters,
  ): Promise<PaginatedChildrenResult> {
    const params = {
      page: 1,
      page_size: filters?.page_size || 200,
      ...(filters ? convertFiltersToQueryParams(filters) : {}),
    };

    const response = await fetchAPI(`items/${id}/children/`, {
      params,
    });
    const data = await response.json();

    return {
      children: jsonToItems(data.results),
      pagination: {
        currentPage: params.page,
        totalCount: data.count,
        hasMore: data.next !== null,
      },
    };
  }

  async getTree(id: string): Promise<Item> {
    const response = await fetchAPI(`items/${id}/tree/`);
    const data = await response.json();
    return jsonToItem(data);
  }

  async moveItem(id: string, parentId?: string): Promise<void> {
    const payload = {
      ...(parentId ? { target_item_id: parentId } : {}),
    };
    await fetchAPI(
      `items/${id}/move/`,
      {
        method: "POST",
        body: JSON.stringify(payload),
      },
      {
        // A move can be rejected (e.g. quota gate): let the caller toast the
        // error instead of redirecting the whole app to the 403 page.
        redirectOn40x: false,
      },
    );
  }

  async getItemAccesses(itemId: string): Promise<Access[]> {
    const response = await fetchAPI(`items/${itemId}/accesses/`);
    const data = await response.json();
    return data;
  }

  async createAccess(data: DTOCreateAccess): Promise<void> {
    await fetchAPI(`items/${data.itemId}/accesses/`, {
      method: "POST",
      body: JSON.stringify({
        user_id: data.userId,
        role: data.role,
      }),
    });
  }

  async batchShare(payload: DTOBatchShare): Promise<void> {
    await fetchAPI(`items/${payload.itemId}/batch-share/`, {
      method: "POST",
      body: JSON.stringify({
        rows: payload.rows,
      }),
    });
  }

  async deleteAccess(payload: DTODeleteAccess): Promise<void> {
    await fetchAPI(`items/${payload.itemId}/accesses/${payload.accessId}/`, {
      method: "DELETE",
    });
  }

  async updateLinkConfiguration(
    payload: DTOUpdateLinkConfiguration,
  ): Promise<void> {
    const { itemId, ...rest } = payload;
    await fetchAPI(`items/${itemId}/link-configuration/`, {
      method: "PUT",
      body: JSON.stringify(rest),
    });
  }

  async updateAccess({
    itemId,
    accessId,
    ...payload
  }: DTOUpdateAccess): Promise<Access | void> {
    const response = await fetchAPI(`items/${itemId}/accesses/${accessId}/`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    });

    if (response.status === 204) {
      return;
    }

    const data = await response.json();
    return data;
  }

  async createInvitation(payload: DTOCreateInvitation): Promise<Invitation> {
    const response = await fetchAPI(`items/${payload.itemId}/invitations/`, {
      method: "POST",
      body: JSON.stringify({
        email: payload.email,
        role: payload.role,
      }),
    });
    const data = await response.json();
    return data;
  }

  async deleteInvitation(payload: DTODeleteInvitation): Promise<void> {
    await fetchAPI(
      `items/${payload.itemId}/invitations/${payload.invitationId}/`,
      {
        method: "DELETE",
      },
    );
  }

  async updateInvitation(payload: DTOUpdateInvitation): Promise<Invitation> {
    const response = await fetchAPI(
      `items/${payload.itemId}/invitations/${payload.invitationId}/`,
      {
        method: "PATCH",
        body: JSON.stringify(payload),
      },
    );
    const data = await response.json();
    return data;
  }

  async getItemInvitations(itemId: string): Promise<APIList<Invitation>> {
    const response = await fetchAPI(`items/${itemId}/invitations/`);
    const data = await response.json();
    return data;
  }

  async moveItems(ids: string[], parentId?: string): Promise<void> {
    for (const id of ids) {
      await this.moveItem(id, parentId);
    }
  }

  async createFolder(data: {
    title: string;
    parentId?: string;
  }): Promise<Item> {
    const { parentId, ...rest } = data;
    const url = parentId ? `items/${parentId}/children/` : `items/`;
    const response = await fetchAPI(url, {
      method: "POST",
      body: JSON.stringify({
        ...rest,
        type: ItemType.FOLDER,
      }),
    });
    const item = await response.json();
    return jsonToItem(item);
  }

  async createWorkspace(data: {
    title: string;
    description: string;
  }): Promise<Item> {
    const response = await fetchAPI(`items/`, {
      method: "POST",
      body: JSON.stringify({
        ...data,
        type: ItemType.FOLDER,
      }),
    });
    const item = await response.json();
    return jsonToItem(item);
  }

  async updateWorkspace(item: Partial<Item>): Promise<Item> {
    return this.updateItem(item);
  }

  async deleteWorkspace(id: string): Promise<void> {
    return this.deleteItems([id]);
  }

  async getRecentItems(
    filters?: ItemFilters,
  ): Promise<PaginatedChildrenResult> {
    const response = await fetchAPI(`items/recents/`, {
      params: { ...convertFiltersToQueryParams(filters ?? {}), page_size: 200 },
    });
    const data = await response.json();
    return {
      children: jsonToItems(data.results),
      pagination: {
        currentPage: filters?.page ?? 1,
        totalCount: data.count,
        hasMore: data.next !== null,
      },
    };
  }

  async getFavoriteItems(
    filters?: ItemFilters,
  ): Promise<PaginatedChildrenResult> {
    const response = await fetchAPI(`items/favorites/`, {
      params: { ...convertFiltersToQueryParams(filters ?? {}), page_size: 200 },
    });

    const data = await response.json();
    return {
      children: jsonToItems(data.results),
      pagination: {
        currentPage: filters?.page ?? 1,
        totalCount: data.count,
        hasMore: data.next !== null,
      },
    };
  }

  async createFavoriteItem(itemId: string): Promise<void> {
    await fetchAPI(`items/${itemId}/favorite/`, {
      method: "POST",
    });
  }

  async deleteFavoriteItem(itemId: string): Promise<void> {
    await fetchAPI(`items/${itemId}/favorite/`, {
      method: "DELETE",
    });
  }

  createFile(data: Parameters<Driver["createFile"]>[0]) {
    let abortUpload: (() => void) | undefined;
    let cancelReservation: (() => Promise<Response>) | undefined;
    let aborted = false;
    const abortController = new AbortController();

    const abort = async () => {
      aborted = true;
      abortUpload?.();
      abortController.abort();
    };

    const promise = (async () => {
      const { parentId, file, uploadAcl, versionOf, progressHandler, filename } =
        data;
      const hashContent = Boolean(versionOf || data.hashContent);
      // Reserve the first 10% for hashing and the last 10% for upload-ended.
      const hashShare = hashContent ? 10 : 0;
      let lastProgress = 0;
      const uploadHash = hashContent
        ? await hashFile(file, () => aborted, (bytesRead) => {
            const progress = Math.floor((bytesRead / file.size) * hashShare);
            if (progress > lastProgress) {
              lastProgress = progress;
              progressHandler?.(progress);
            }
          })
        : undefined;
      if (aborted) throw new DOMException("Upload cancelled", "AbortError");
      const url = versionOf
        ? `items/${versionOf.id}/versions/`
        : parentId
          ? `items/${parentId}/children/`
          : "items/";
      const response = await fetchAPI(
        url,
        {
          method: "POST",
          // A cancellation still needs the token if the server already reserved space.
          signal: versionOf ? undefined : abortController.signal,
          body: JSON.stringify({
            ...(!versionOf && { type: ItemType.FILE, filename }),
            size: file.size,
            upload_hash: uploadHash,
          }),
        },
        {
          redirectOn40x: false,
        },
      );
      const reservation: Item | VersionUploadPolicy = await response.json();
      if (!reservation.policy) throw new Error("No policy found");

      let confirmUrl: string;
      let confirmBody: string | undefined;
      if (versionOf) {
        if (!("upload_token" in reservation) || !reservation.upload_token) {
          throw new Error("Missing version upload token");
        }
        confirmUrl = `${url}upload-ended/`;
        confirmBody = JSON.stringify({ upload_token: reservation.upload_token });
        cancelReservation = () =>
          fetchAPI(
            `${url}cancel-upload/`,
            { method: "POST", body: confirmBody, keepalive: true },
            { redirectOn40x: false },
          );
      } else {
        if (!("id" in reservation)) throw new Error("Missing item ID");
        const item = jsonToItem(reservation);
        confirmUrl = `items/${item.id}/upload-ended/`;
        // Only new files can skip the transfer with a proof of possession.
        const attached = item.upload_challenge
          ? await answerUploadChallenge(item, file, abortController.signal)
          : undefined;
        if (attached) {
          progressHandler?.(100);
          return attached;
        }
      }

      if (aborted) {
        throw new DOMException("Upload cancelled", "AbortError");
      }

      const progressHandlerProxy = (progress: number) => {
        progressHandler?.(hashShare + (progress * (90 - hashShare)) / 100);
      };

      const upload = uploadFile(
        reservation.policy,
        file,
        uploadAcl,
        progressHandlerProxy,
        uploadHash,
      );
      abortUpload = upload.abort;

      if (aborted) {
        upload.abort();
        throw new DOMException("Upload cancelled", "AbortError");
      }

      await upload.promise;

      if (aborted) {
        throw new DOMException("Upload cancelled", "AbortError");
      }

      const uploadEndedResponse = await fetchAPI(
        confirmUrl,
        {
          method: "POST",
          signal: abortController.signal,
          body: confirmBody,
        },
        {
          redirectOn40x: false,
        },
      );

      cancelReservation = undefined;
      progressHandler?.(100);

      if (versionOf) {
        // Confirmation returns a version. A failed refresh must not retry a committed upload.
        return this.getItem(versionOf.id, { redirectOn40x: false }).catch(
          () => versionOf,
        );
      }

      // Return the item as finalized by upload-ended (url, mimetype, upload
      // state...) rather than the pending one returned at creation.
      return jsonToItem(await uploadEndedResponse.json());
    })().finally(async () => {
      if (cancelReservation) {
        // Preserve the original failure if cleanup must wait for the daily job.
        await cancelReservation().catch(() => undefined);
      }
    });

    return { promise, abort };
  }

  async createFileFromTemplate(data: {
    parentId?: string;
    extension: string;
    title: string;
  }): Promise<Item> {
    const url = data.parentId ? `items/${data.parentId}/children/` : `items/`;

    const response = await fetchAPI(
      url,
      {
        method: "POST",
        body: JSON.stringify({
          type: "file",
          extension: data.extension,
          title: data.title,
        }),
      },
      {
        // When entitlements are falsy, the backend returns a 403 error.
        // We don't want to redirect to the login page in this case, instead
        // we want to show an error.
        redirectOn40x: false,
      },
    );
    return jsonToItem(await response.json());
  }

  async duplicateItem(id: string): Promise<Item> {
    const response = await fetchAPI(
      `items/${id}/duplicate/`,
      {
        method: "POST",
      },
      {
        // A duplication can be rejected (e.g. quota gate): let the global
        // handler toast the error instead of redirecting to the 403 page.
        redirectOn40x: false,
      },
    );
    return jsonToItem(await response.json());
  }

  async leaveItem(id: string): Promise<void> {
    await fetchAPI(`items/${id}/leave/`, {
      method: "POST",
    });
  }

  async convertItem(itemId: string): Promise<Item> {
    const response = await fetchAPI(`items/${itemId}/convert/`, {
      method: "POST",
    });
    return jsonToItem(await response.json());
  }

  async getItemsDeletionInfo(
    ids: string[],
  ): Promise<Record<string, ItemDeletionInfo>> {
    // The API bounds the number of ids per request, so split large selections.
    const metadata: Record<string, ItemDeletionInfo> = {};
    for (let i = 0; i < ids.length; i += DELETION_INFO_MAX_IDS) {
      const response = await fetchAPI(
        "items/deletion-info/",
        {
          method: "POST",
          body: JSON.stringify({
            ids: ids.slice(i, i + DELETION_INFO_MAX_IDS),
          }),
        },
        { redirectOn40x: false },
      );
      Object.assign(metadata, await response.json());
    }
    return metadata;
  }

  async deleteItems(ids: string[]): Promise<void> {
    for (const id of ids) {
      await fetchAPI(
        `items/${id}/`,
        { method: "DELETE" },
        { redirectOn40x: false },
      );
    }
  }

  async hardDeleteItems(ids: string[]): Promise<void> {
    for (const id of ids) {
      await fetchAPI(`items/${id}/hard-delete/`, {
        method: "DELETE",
      });
    }
  }

  async getWopiInfo(itemId: string): Promise<WopiInfo> {
    const response = await fetchAPI(`items/${itemId}/wopi/`);
    const data = await response.json();
    return data;
  }

  async getEntitlements(): Promise<Entitlements> {
    const response = await fetchAPI(`entitlements/`);
    const data = await response.json();
    return data;
  }

  async confirmUserReconciliation(
    userType: "active" | "inactive",
    confirmationId: string,
  ): Promise<void> {
    await fetchAPI(`user-reconciliations/${userType}/${confirmationId}/`);
  }
}

// eslint-disable-next-line @typescript-eslint/no-explicit-any
const jsonToItems = (data: any[]): Item[] => {
  return data.map((v) => jsonToItem(v));
};

// eslint-disable-next-line @typescript-eslint/no-explicit-any
const jsonToItem = (data: any): Item => {
  const item = {
    ...data,
    title:
      data.type === ItemType.RESTRICTION
        ? (data.target?.title ?? data.title)
        : data.title,
    updated_at: new Date(data.updated_at),
  };
  if (data.children) {
    // eslint-disable-next-line @typescript-eslint/no-explicit-any
    item.children = data.children.map((v: any) => jsonToItem(v));
  }
  return item;
};

/**
 * Compute the SHA-256 of a file chunk by chunk, so a large file does not fill the memory.
 * @param file The file to hash.
 * @param isAborted Tells if the user cancelled the upload.
 * @param onProgress Reports the number of bytes processed.
 * @returns The hash in lowercase hexadecimal.
 */
export const hashFile = async (
  file: Blob,
  isAborted: () => boolean = () => false,
  onProgress?: (bytesRead: number) => void,
): Promise<string> => {
  const hasher = (await createSHA256()).init();
  const reader = file.stream().getReader();
  let bytesRead = 0;
  for (;;) {
    const { done, value } = await reader.read();
    if (isAborted()) {
      await reader.cancel();
      throw new DOMException("Upload cancelled", "AbortError");
    }
    if (done) {
      return hasher.digest("hex");
    }
    hasher.update(value);
    bytesRead += value.byteLength;
    onProgress?.(bytesRead);
  }
};

/**
 * Prove to the backend that the client has the content of a file: send the hash of the
 * range that the backend asks for.
 * @returns The item attached to the known content, or undefined when the file must be uploaded.
 */
const answerUploadChallenge = async (
  item: Item,
  file: File,
  signal: AbortSignal,
): Promise<Item | undefined> => {
  const { offset, length } = item.upload_challenge!;
  const digest = await hashFile(
    file.slice(offset, offset + length),
    () => signal.aborted,
  );
  try {
    const response = await fetchAPI(
      `items/${item.id}/upload-challenge/`,
      { method: "POST", body: JSON.stringify({ digest }), signal },
      { redirectOn40x: false },
    );
    return jsonToItem(await response.json());
  } catch (error) {
    // The backend does not have this content, or does not say: the file must be uploaded.
    if (
      error instanceof APIError &&
      error.code === 400 &&
      errorToCode(error) === "upload_challenge_failed"
    ) {
      return undefined;
    }
    throw error;
  }
};

const CHECKSUM_HEADER = "x-amz-checksum-sha256";

/**
 * Upload a file, using XHR so we can report on progress through a handler.
 * The hash of the file, when the driver computed it, goes in the checksum header.
 * @param url The URL to PUT the file to.
 * @param file The file to upload.
 * @param acl The ACL signed in the upload policy, absent when the policy signs none.
 * @param progressHandler A handler that receives progress updates as a single integer `0 <= x <= 100`.
 */
export const uploadFile = (
  url: string,
  file: File,
  acl: string | undefined,
  progressHandler: (progress: number) => void,
  hash?: string,
): { promise: Promise<unknown>; abort: () => void } => {
  const xhr = new XMLHttpRequest();
  const promise = new Promise((resolve, reject) => {
    xhr.open("PUT", url);
    if (acl) {
      xhr.setRequestHeader("X-amz-acl", acl);
    }
    // The storage refuses an upload without a header that the policy signs.
    const signedHeaders =
      new URL(url).searchParams.get("X-Amz-SignedHeaders")?.split(";") ?? [];
    if (hash && signedHeaders.includes(CHECKSUM_HEADER)) {
      const bytes = hash.match(/../g)!.map((byte) => parseInt(byte, 16));
      xhr.setRequestHeader(CHECKSUM_HEADER, btoa(String.fromCharCode(...bytes)));
    }
    xhr.setRequestHeader("Content-Type", file.type);

    xhr.addEventListener("error", reject);
    xhr.addEventListener("abort", () =>
      reject(new DOMException("Upload cancelled", "AbortError")),
    );

    xhr.addEventListener("readystatechange", () => {
      if (xhr.readyState === 4) {
        if (xhr.status === 200) {
          // Make sure to always set the progress to 100% when the upload is done.
          // Because 'progress' event listener is not called when the file size is 0.
          progressHandler(100);
          return resolve(true);
        }
        if (xhr.status === 0) {
          // Aborted - already handled by abort listener
          return;
        }
        reject(new Error(`Failed to perform the upload on ${url}.`));
      }
    });

    xhr.upload.addEventListener("progress", (progressEvent) => {
      if (progressEvent.lengthComputable) {
        progressHandler(
          Math.floor((progressEvent.loaded / progressEvent.total) * 100),
        );
      }
    });

    xhr.send(file);
  });
  return { promise, abort: () => xhr.abort() };
};
