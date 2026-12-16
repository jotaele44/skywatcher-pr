// Keyboard access for scrolling containers.
//
// A container that scrolls and holds nothing focusable cannot be scrolled from
// the keyboard unless it is itself a tab stop. Making every such container a
// permanent tab stop adds stops that do nothing, so `scrollRegion` adds the
// stop only while the container has content to scroll and nothing inside it
// can take focus (a table of links is scrolled by moving through the links).
//
// Usage: <div className="overflow-x-auto" {...scrollRegion("Airports table")}>
//
// The label names the container for assistive technology, and like the tab
// stop it is there only while the container scrolls: a box with nothing to
// scroll is not announced as a group. Pass no label for an element that
// already has a role and a name of its own, such as <main>.
//
// App-local on purpose. The shared design system has the same behaviour as
// FederationScrollRegion (@pr-federation/react, unreleased at the time of
// writing); replace this with it when the package pin moves.

const FOCUSABLE =
  'a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])';

export function needsTabStop(node) {
  const scrolls = node.scrollHeight > node.clientHeight + 1 || node.scrollWidth > node.clientWidth + 1;
  return scrolls && !node.querySelector(FOCUSABLE);
}

// Sets an attribute only when it changes, so the mutation observer below is
// not woken by its own writes.
function setAttr(node, name, value) {
  if (value === null) {
    if (node.hasAttribute(name)) node.removeAttribute(name);
  } else if (node.getAttribute(name) !== value) {
    node.setAttribute(name, value);
  }
}

export function scrollRegion(label) {
  let observers = [];
  const ref = (node) => {
    for (const observer of observers) observer.disconnect();
    observers = [];
    if (!node) return;
    // Observers call this with their own arguments, so focus is never taken
    // from a parameter; it is read from the document each time.
    const measure = () => {
      const needed = needsTabStop(node);
      // A box that stops scrolling while it has focus keeps focus (and its
      // name) rather than dropping it on <body>; it just leaves the tab order.
      const focused = node.ownerDocument?.activeElement === node;
      setAttr(node, "tabindex", needed ? "0" : focused ? "-1" : null);
      if (label) {
        const named = needed || focused;
        setAttr(node, "role", named ? "group" : null);
        setAttr(node, "aria-label", named ? label : null);
      }
    };
    let resize = null;
    // Children added later can overflow the box without resizing it, so they
    // are watched for size as well.
    const watchChildren = () => {
      if (!resize) return;
      resize.disconnect();
      resize.observe(node);
      for (const child of node.children) resize.observe(child);
    };
    measure();
    // Once focus leaves, a box kept only because it had focus is measured
    // again, so a box with nothing to scroll is not left named or focusable.
    // When the whole window or tab loses focus, the box gets a blur event but
    // is still the document's active element, and focus returns to it when
    // the person comes back; it is left alone then, so focus is not dropped
    // on <body>.
    const onBlur = () => {
      if (node.ownerDocument?.activeElement === node) return;
      measure();
    };
    node.addEventListener("blur", onBlur);
    observers.push({ disconnect: () => node.removeEventListener("blur", onBlur) });
    if (typeof ResizeObserver === "function") {
      resize = new ResizeObserver(measure);
      watchChildren();
      observers.push(resize);
    }
    if (typeof MutationObserver === "function") {
      const mutation = new MutationObserver(() => {
        watchChildren();
        measure();
      });
      mutation.observe(node, {
        childList: true,
        subtree: true,
        attributes: true,
        attributeFilter: ["disabled", "tabindex", "href", "hidden"],
      });
      observers.push(mutation);
    }
  };
  return { ref };
}
