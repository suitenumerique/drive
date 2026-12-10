import preview from "../../../../../.storybook/preview";
import {
  EmbeddedExplorer,
  useEmbeddedExplorer,
} from "@/features/explorer/components/embedded-explorer/EmbeddedExplorer";
import { GlobalExplorerProvider } from "@/features/explorer/components/GlobalExplorerContext";
import { ConfigContext } from "@/features/config/ConfigProvider";
import { ApiConfig } from "@/features/drivers/types";
import "./EmbeddedExplorer.stories.scss";

type Frame = "bounded" | "content" | "component";

type DemoProps = {
  /** "bounded": the parent gives the explorer a fixed height (move modal on
   * desktop, SDK picker). "content": the explorer is as tall as its content
   * (move modal on mobile). "component": the explorer keeps its own default
   * height. */
  frame: Frame;
  frameHeight: number;
  isCompact: boolean;
  showSearch: boolean;
  initialFolderId?: string;
};

const Demo = ({ frame, frameHeight, initialFolderId, ...props }: DemoProps) => {
  const explorer = useEmbeddedExplorer({
    initialFolderId,
    isCompact: props.isCompact,
    gridProps: {
      gridActionsCell: () => <div />,
      disableItemDragAndDrop: true,
    },
  });

  return (
    <div
      className={`embedded-explorer-story embedded-explorer-story--${frame}`}
      style={frame === "bounded" ? { height: frameHeight } : undefined}
    >
      <EmbeddedExplorer {...explorer} showSearch={props.showSearch} />
    </div>
  );
};

// The grid still reads the app explorer context (see the TODO of
// EmbeddedExplorer), which reads the app config: provide both as the SDK
// picker does.
const CONFIG = { value: { config: {} as ApiConfig } };

const DemoInApp = (props: DemoProps) => (
  <ConfigContext.Provider value={CONFIG.value}>
    <GlobalExplorerProvider displayMode="sdk" itemId="" onNavigate={() => {}}>
      <Demo {...props} />
    </GlobalExplorerProvider>
  </ConfigContext.Provider>
);

const meta = preview.meta({
  title: "Explorer/EmbeddedExplorer",
  component: DemoInApp,
  args: {
    frame: "bounded",
    frameHeight: 360,
    isCompact: true,
    showSearch: true,
  },
  argTypes: {
    frame: {
      control: "inline-radio",
      options: ["bounded", "content", "component"],
    },
    frameHeight: { control: { type: "range", min: 120, max: 800, step: 10 } },
    isCompact: { control: "boolean" },
    showSearch: { control: "boolean" },
    initialFolderId: { control: false },
  },
  parameters: {
    controls: {
      include: ["frame", "frameHeight", "isCompact", "showSearch"],
    },
  },
});

export const Loaded = meta.story();

export const FewItems = meta.story({
  parameters: { driveApi: "few" },
});

export const Loading = meta.story({
  parameters: { driveApi: "loading" },
});

export const Empty = meta.story({
  parameters: { driveApi: "empty" },
});

export const InsideAFolder = meta.story({
  args: { initialFolderId: "projects" },
});

export const EmptyFolder = meta.story({
  args: { initialFolderId: "empty" },
});

export const LoadingWithoutBoundedHeight = meta.story({
  args: { frame: "content" },
  parameters: { driveApi: "loading" },
});

export const EmptyWithoutBoundedHeight = meta.story({
  args: { frame: "content" },
  parameters: { driveApi: "empty" },
});

export const WithoutSearch = meta.story({
  args: { showSearch: false },
});

export const NotCompact = meta.story({
  args: { isCompact: false },
});
