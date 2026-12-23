import { Item } from "@/features/drivers/types";
import { useDraggable } from "@dnd-kit/core";

type DraggableProps = {
  disabled?: boolean;
  item: Item;
  children: React.ReactNode;
  id: string;
  style?: React.CSSProperties;
  className?: string;
};
export const Draggable = (props: DraggableProps) => {
  const { listeners, setNodeRef } = useDraggable({
    id: props.id,
    disabled: props.disabled,
    data: {
      item: props.item,
    },
  });

  // No dnd-kit attributes: they make each row wrapper a nameless button.
  // Drag is pointer only; moving by keyboard goes through the action menu.
  return (
    <div
      ref={setNodeRef}
      {...listeners}
      className={props.className}
      style={props.style}
    >
      {props.children}
    </div>
  );
};
