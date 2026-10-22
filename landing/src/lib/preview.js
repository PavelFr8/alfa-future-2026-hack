// Keep the entire unscaled canvas inside the available area, including its shadow.
export function fitPreview(viewportWidth, viewportHeight, contentWidth, contentHeight, inset = 24) {
  if ([viewportWidth, viewportHeight, contentWidth, contentHeight].some(value => !Number.isFinite(value) || value <= 0)) return 0;
  return Math.max(0, Math.min(1, (viewportWidth - inset * 2) / contentWidth, (viewportHeight - inset * 2) / contentHeight));
}
