import {
  IconSize,
  Modal,
  ModalProps,
  ModalSize,
  useModals,
  QuickSearch,
  QuickSearchGroup,
  QuickSearchItemTemplate,
  SmartScroller,
} from "@gouvfr-lasuite/ui-components";
import { Enter } from "@gouvfr-lasuite/ui-components/icons";
import { useTranslation } from "react-i18next";

import { useEffect, useRef, useState } from "react";
import { Item } from "@/features/drivers/types";
import {
  getNavigableItem,
  isFolder,
  isFolderAccessDenied,
} from "@/features/drivers/utils";
import { getDriver } from "@/features/config/Config";
import { ItemIcon } from "../../icons/ItemIcon";
import {
  NavigationEventType,
  useGlobalExplorer,
} from "../../GlobalExplorerContext";
import {
  ExplorerFilterCategory,
  ExplorerFilterContact,
  ExplorerFilterLocation,
  ExplorerFilterModified,
  ExplorerFilterSource,
  handleFilterChange,
  trackFilterApplied,
} from "@/features/explorer/components/filters";
import { ItemFilters } from "@/features/drivers/Driver";
import { clearFromRoute, getItemTitle } from "@/features/explorer/utils/utils";
import { messageModalTrashNavigate } from "../../trash/utils";
import { useAuth } from "@/features/auth/Auth";
import { openWopiInNewTab } from "@/features/wopi/openWopi";
import { itemToPreviewFile } from "@/features/explorer/utils/utils";

type ExplorerSearchModalProps = Pick<ModalProps, "isOpen" | "onClose"> & {
  defaultFilters?: ItemFilters;
};

export const ExplorerSearchModal = (props: ExplorerSearchModalProps) => {
  const { t } = useTranslation();
  const { user } = useAuth();
  const [inputValue, setInputValue] = useState<string>("");
  const [filters, setFilters] = useState<ItemFilters>(
    props.defaultFilters || {},
  );

  const searchUserTimeoutRef = useRef<NodeJS.Timeout>(null);
  // Every search gets a number, and only the latest one may show its results:
  // a request cannot be cancelled, and its response must not bring back the
  // results of a keyword or a filter that changed since, e.g. a reset filter.
  const lastSearchIdRef = useRef(0);
  const [items, setItems] = useState<Item[]>([]);

  const driver = getDriver();
  const [loading, setLoading] = useState(false);
  const { onNavigate, setPreviewItem, setPreviewItems } = useGlobalExplorer();

  const onSearch = () => {
    const searchId = ++lastSearchIdRef.current;
    if (searchUserTimeoutRef.current) {
      clearTimeout(searchUserTimeoutRef.current);
    }

    if (inputValue === "" && Object.keys(filters).length === 0) {
      setItems([]);
      setLoading(false);
      return;
    }

    searchUserTimeoutRef.current = setTimeout(async () => {
      setLoading(true);
      const items = await driver.searchItems({
        ...filters,
        title: inputValue,
      });
      if (searchId !== lastSearchIdRef.current) {
        return;
      }
      setItems(items);
      setLoading(false);
    }, 300);
  };

  useEffect(() => {
    onSearch();
  }, [filters, inputValue]);

  const onInputChange = (str: string) => {
    setInputValue(str);
  };

  const onFilterChange = (name: string, value: unknown) => {
    setFilters(handleFilterChange(filters, name, value));
    trackFilterApplied(name, value, "search");
  };

  const modals = useModals();

  const onItemClick = (item: Item) => {
    if (isFolder(item) && !isFolderAccessDenied(item)) {
      const navigableItem = getNavigableItem(item);
      if (!navigableItem) return;
      if (item.deleted_at) {
        messageModalTrashNavigate(modals);
      } else {
        clearFromRoute();
        onNavigate({
          item: navigableItem,
          type: NavigationEventType.ITEM,
        });
        props.onClose();
      }
    } else {
      if (!isFolderAccessDenied(item) && item.is_wopi_supported) {
        openWopiInNewTab(itemToPreviewFile(item));
        props.onClose();
        return;
      }
      setPreviewItems([item]);
      setPreviewItem(item);
      inputTextSelected.current = false;
    }
  };

  const inputTextSelected = useRef<boolean>(false);
  useEffect(() => {
    if (!props.isOpen) {
      inputTextSelected.current = false;
    }
  }, [props.isOpen]);

  return (
    <Modal
      {...props}
      closeOnClickOutside
      size={ModalSize.MEDIUM}
      title={t("explorer.search.modal.title")}
    >
      <div
        className="explorer__search__modal"
        ref={(ref) => {
          if (inputTextSelected.current) {
            return;
          }
          // We select the input content when the modal is opened.
          const input = ref?.querySelector(
            ".quick-search-input-container input",
          ) as HTMLInputElement;
          input?.focus();
          input?.select();
          inputTextSelected.current = true;
        }}
      >
        <QuickSearch
          onFilter={onInputChange}
          inputValue={inputValue}
          loading={loading}
          placeholder={t("explorer.search.modal.placeholder")}
        >
          <SmartScroller className="explorer__search__modal__filters">
            <h3 className="explorer__filters__heading">
              {t("explorer.filters.heading")}
            </h3>
            <div className="explorer__search__modal__filters__inputs">
              <ExplorerFilterLocation
                value={filters?.location ?? null}
                onChange={(value) => onFilterChange("location", value)}
              />
              <ExplorerFilterCategory
                value={filters?.category ?? null}
                onChange={(value) => onFilterChange("category", value)}
              />
              {/* Contacts and user search both require authentication. */}
              {user && (
                <ExplorerFilterContact
                  value={filters?.contact}
                  onChange={(value) => onFilterChange("contact", value)}
                />
              )}
              <ExplorerFilterModified
                onChange={(value) => onFilterChange("modified", value)}
                value={filters?.modified}
              />
              <ExplorerFilterSource
                value={filters?.source_app ?? null}
                onChange={(value) => onFilterChange("source_app", value)}
              />
            </div>
          </SmartScroller>
          {items.length > 0 && (
            <div className="explorer__search__modal__items__container">
              <div className="explorer__search__modal__items">
                <QuickSearchGroup
                  onSelect={onItemClick}
                  renderElement={(element) => <SearchItem item={element} />}
                  group={{
                    groupName: t("explorer.search.modal.results"),
                    elements: items,
                  }}
                />
              </div>
            </div>
          )}
        </QuickSearch>
      </div>
    </Modal>
  );
};

const SearchItem = ({ item }: { item: Item }) => {
  const { t } = useTranslation();
  const shouldShowAncestors =
    (item.parents && item.parents.length > 0) || item.deleted_at;
  return (
    <QuickSearchItemTemplate
      right={
        <Enter
          aria-hidden="true"
          className="explorer__search__modal__item__right-icon"
        />
      }
      left={
        <div
          className="explorer__search__modal__item"
          data-testid="search-item"
        >
          <div className="explorer__search__modal__item__icon">
            <ItemIcon item={item} size={IconSize.LARGE} />
          </div>
          <div className="explorer__search__modal__item__content">
            <div className="explorer__search__modal__item__content__title">
              {getItemTitle(item)}
            </div>
            {shouldShowAncestors && (
              <div className="explorer__search__modal__item__content__ancestors">
                {item.deleted_at
                  ? t("explorer.tree.trash")
                  : item.parents
                      ?.map((ancestor) => getItemTitle(ancestor))
                      .join(" / ")}
              </div>
            )}
          </div>
        </div>
      }
    />
  );
};
