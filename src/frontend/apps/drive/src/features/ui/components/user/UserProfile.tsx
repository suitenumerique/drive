import {
  DropdownMenu,
  Icon,
  IconSize,
  useDropdownMenu,
  UserMenu,
  Button,
} from "@gouvfr-lasuite/ui-components";
import { useAuth } from "@/features/auth/Auth";
import { logout } from "@/features/auth/Auth";
import { LanguagePickerUserMenu } from "@/features/layouts/components/header/Header";
import { LANGUAGES } from "@/features/i18n/conf";
import { AnonymousCTA } from "../anonymous-cta/AnonymousCTA";
import { useTranslation } from "react-i18next";
import { useRouter } from "next/router";
import { useClipboard } from "@/hooks/useCopyToClipboard";
import { useConfig } from "@/features/config/ConfigProvider";

export const UserProfile = () => {
  const { user } = useAuth();
  const { config } = useConfig();
  const { t } = useTranslation();
  const router = useRouter();
  return (
    <div className="user-profile">
      {user ? (
        <UserMenu
          user={user}
          logout={logout}
          actions={
            <>
              {config.MCP_ENABLED && (
                <Button
                  variant="tertiary"
                  size="small"
                  icon={<Icon name="hub" size={IconSize.SMALL} />}
                  onClick={() => router.push("/mcp/applications")}
                >
                  {t("mcp.applications.title")}
                </Button>
              )}
              <LanguagePickerUserMenu />
            </>
          }
        />
      ) : (
        <>
          <AnonymousDropdownMenu />
          <AnonymousCTA />
        </>
      )}
    </div>
  );
};

const AnonymousDropdownMenu = () => {
  const { isOpen, setIsOpen } = useDropdownMenu();
  const { t, i18n } = useTranslation();
  const copyToClipboard = useClipboard();

  return (
    <DropdownMenu
      isOpen={isOpen}
      onOpenChange={setIsOpen}
      options={[
        {
          icon: <Icon name="link" size={IconSize.SMALL} />,
          label: t("anonymous_dropdown_menu.copy_link"),
          callback: () => {
            copyToClipboard(window.location.href);
          },
        },
        {
          icon: <Icon name="language" size={IconSize.SMALL} />,
          label: t("anonymous_dropdown_menu.languages"),
          children: LANGUAGES.map((language) => ({
            label: language.label,
            callback: () => {
              i18n.changeLanguage(language.value);
            },
          })),
        },
      ]}
    >
      <Button
        icon={<Icon name="more_horiz" />}
        variant="tertiary"
        aria-label={t("anonymous_dropdown_menu.button")}
        onClick={() => setIsOpen(!isOpen)}
        data-testid="anonymous-dropdown-menu"
      />
    </DropdownMenu>
  );
};
