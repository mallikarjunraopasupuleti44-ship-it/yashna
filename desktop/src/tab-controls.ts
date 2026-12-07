import type { Event, Input } from "electron";
interface Controls {
  create(): void;
  close(id: unknown): void;
  select(id: unknown): void;
  move(id: unknown, delta: -1 | 1): void;
  cycle(): void;
  active: string;
}
export function tabCommand(tabs: Controls, command: unknown, id: unknown) {
  switch (command) {
    case "create":
      if (id !== undefined) throw Error("Unexpected tab ID");
      tabs.create();
      break;
    case "close":
      tabs.close(id);
      break;
    case "select":
      tabs.select(id);
      break;
    case "left":
      tabs.move(id, -1);
      break;
    case "right":
      tabs.move(id, 1);
      break;
    default:
      throw Error("Unknown tab command");
  }
}
export function tabShortcut(
  e: Event,
  input: Input,
  tabs: Controls,
  openPrivate: () => void,
  focus: () => void,
) {
  if (input.type !== "keyDown" || !input.control || input.alt || input.meta)
    return;
  const key = input.key.toLowerCase();
  if (input.shift ? key !== "n" : !["w", "t", "tab"].includes(key)) return;
  e.preventDefault();
  if (input.isAutoRepeat) return;
  if (input.shift) {
    openPrivate();
    return;
  }
  if (key === "w") tabs.close(tabs.active);
  else if (key === "t") tabs.create();
  else tabs.cycle();
  focus();
}
