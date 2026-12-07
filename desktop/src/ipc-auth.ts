interface Frame {
  url: string;
}
export function authorize(
  event: { sender: unknown; senderFrame: Frame | null },
  owner: { mainFrame: Frame; isDestroyed(): boolean } | undefined,
  url: string,
  closing: boolean,
) {
  if (
    closing ||
    !owner ||
    owner.isDestroyed() ||
    event.sender !== owner ||
    event.senderFrame !== owner.mainFrame ||
    event.senderFrame.url !== url
  )
    throw Error("Unauthorized");
}
