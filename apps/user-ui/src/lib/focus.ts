// Focus for a field the person's own action just revealed (P105-S18,
// ADR 0286, docs/accessibility/patterns.md): a reply box, a rename field, a
// reason input. A stable callback ref, so it runs once when the element
// mounts, unlike `autoFocus`, which jsx-a11y rejects because it also fires
// on page load. Never use it for content that appears without a user action.
export function focusOnMount(element: HTMLElement | null): void {
  element?.focus();
}
