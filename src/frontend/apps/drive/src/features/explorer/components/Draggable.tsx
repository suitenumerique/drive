import { Item } from "@/features/drivers/types";
import { useDraggable } from "@dnd-kit/core";

type DraggableProps = {
  disabled?: boolean;
  item: Item;
  children: React.ReactNode;
  id: string;
  style?: React.CSSProperties;
  className?: string;
  ref?: React.Ref<HTMLDivElement>;
} & Omit<React.HTMLAttributes<HTMLDivElement>, "id" | "style" | "className">;

export const Draggable = ({
  disabled,
  item,
  children,
  id,
  style,
  className,
  ref,
  onKeyDown,
  "aria-describedby": ariaDescribedBy,
  ...triggerProps
}: DraggableProps) => {
  const { attributes, listeners, setNodeRef } = useDraggable({
    id,
    disabled,
    data: {
      item,
    },
  });

  // A wrapping Tooltip passes its ref, handlers and aria-describedby to
  // this div, which takes keyboard focus. It also clears tabIndex, so the
  // drag one is set again. Its keydown only closes it, so it runs first.
  const setRefs = (node: HTMLDivElement | null) => {
    setNodeRef(node);
    if (typeof ref === "function") {
      ref(node);
    } else if (ref) {
      ref.current = node;
    }
  };

  const describedBy = [ariaDescribedBy, attributes["aria-describedby"]]
    .filter(Boolean)
    .join(" ");

  const handlers = {
    ...triggerProps,
    ...listeners,
    onKeyDown: (event: React.KeyboardEvent<HTMLDivElement>) => {
      onKeyDown?.(event);
      listeners?.onKeyDown?.(event);
    },
  };

  return (
    <div
      {...handlers}
      {...attributes}
      ref={setRefs}
      className={className}
      style={style}
      tabIndex={attributes.tabIndex}
      aria-describedby={describedBy || undefined}
    >
      {children}
    </div>
  );
};
