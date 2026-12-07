export function webURL(input: unknown, address = false): string {
  if (typeof input !== "string" || input.length > 8192)
    throw Error("Invalid address");
  let value = input.trim();
  if (address && !/^[a-z][\w+.-]*:/i.test(value)) value = "https://" + value;
  const url = new URL(value);
  if (
    !["https:", "http:"].includes(url.protocol) ||
    !url.hostname ||
    url.username ||
    url.password
  )
    throw Error("Enter an HTTP or HTTPS address without credentials.");
  return url.href;
}
