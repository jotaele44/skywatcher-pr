import { describe, it, expect } from 'vitest';
import { render, screen } from '@testing-library/react';

import { needsTabStop, scrollRegion } from '@/lib/scrollRegion';

// jsdom does no layout, so a box's scroll and client sizes are stubbed. What
// is under test is the decision and the attributes, not the browser's layout;
// the Chromium runtime pass covers the real thing.
function sized(node, { scrollWidth = 0, clientWidth = 0, scrollHeight = 0, clientHeight = 0 }) {
  for (const [name, value] of Object.entries({ scrollWidth, clientWidth, scrollHeight, clientHeight })) {
    Object.defineProperty(node, name, { configurable: true, value });
  }
  return node;
}

describe('needsTabStop', () => {
  it('is true for a box that overflows and holds nothing focusable', () => {
    const box = sized(document.createElement('div'), { scrollWidth: 800, clientWidth: 300 });
    box.innerHTML = '<table><tbody><tr><td>cell</td></tr></tbody></table>';

    expect(needsTabStop(box)).toBe(true);
  });

  it('is false when nothing overflows', () => {
    const box = sized(document.createElement('div'), { scrollWidth: 300, clientWidth: 300 });

    expect(needsTabStop(box)).toBe(false);
  });

  it('is false when the content can already take focus', () => {
    const box = sized(document.createElement('div'), { scrollHeight: 900, clientHeight: 200 });
    box.innerHTML = '<a href="/aircraft">Aircraft</a>';

    expect(needsTabStop(box)).toBe(false);
  });

  it('ignores content that is removed from the tab order', () => {
    const box = sized(document.createElement('div'), { scrollHeight: 900, clientHeight: 200 });
    box.innerHTML = '<button disabled>Off</button><span tabindex="-1">skip</span>';

    expect(needsTabStop(box)).toBe(true);
  });
});

describe('scrollRegion', () => {
  it('names an overflowing box as a group, and only while it overflows', () => {
    const box = sized(document.createElement('div'), { scrollWidth: 800, clientWidth: 300 });
    const { ref } = scrollRegion('Airports table');

    ref(box);
    expect(box).toHaveAttribute('role', 'group');
    expect(box).toHaveAttribute('aria-label', 'Airports table');

    sized(box, { scrollWidth: 300, clientWidth: 300 });
    ref(box);
    expect(box).not.toHaveAttribute('role');
    expect(box).not.toHaveAttribute('aria-label');
  });

  it('gives a box with nothing to scroll no role, name or tab stop', () => {
    render(<div data-testid="box" {...scrollRegion('Short list')} />);

    const box = screen.getByTestId('box');
    expect(box).not.toHaveAttribute('role');
    expect(box).not.toHaveAttribute('aria-label');
    expect(box).not.toHaveAttribute('tabindex');
    expect(screen.queryByRole('group')).toBeNull();
  });

  it('adds no role or name when no label is given', () => {
    const main = sized(document.createElement('main'), { scrollHeight: 900, clientHeight: 200 });
    scrollRegion().ref(main);

    expect(main).toHaveAttribute('tabindex', '0');
    expect(main).not.toHaveAttribute('role');
    expect(main).not.toHaveAttribute('aria-label');
  });

  it('makes an overflowing box a tab stop and removes the stop when it no longer overflows', () => {
    const box = sized(document.createElement('div'), { scrollWidth: 800, clientWidth: 300 });
    const { ref } = scrollRegion('Wide table');

    ref(box);
    expect(box).toHaveAttribute('tabindex', '0');

    sized(box, { scrollWidth: 300, clientWidth: 300 });
    ref(box);
    expect(box).not.toHaveAttribute('tabindex');
  });

  it('keeps focus and its name on a focused box that stops overflowing', () => {
    const box = sized(document.createElement('div'), { scrollWidth: 800, clientWidth: 300 });
    document.body.append(box);
    const { ref } = scrollRegion('Wide table');
    ref(box);
    box.focus();
    expect(document.activeElement).toBe(box);

    sized(box, { scrollWidth: 300, clientWidth: 300 });
    ref(box);
    expect(document.activeElement).toBe(box);
    expect(box).toHaveAttribute('tabindex', '-1');
    expect(box).toHaveAttribute('aria-label', 'Wide table');
    box.remove();
  });

  it('drops the name and the focus-only stop once focus leaves a box that no longer scrolls', () => {
    const box = sized(document.createElement('div'), { scrollWidth: 800, clientWidth: 300 });
    const next = document.createElement('button');
    document.body.append(box, next);
    const { ref } = scrollRegion('Wide table');
    ref(box);
    box.focus();

    sized(box, { scrollWidth: 300, clientWidth: 300 });
    ref(box);
    expect(box).toHaveAttribute('tabindex', '-1');

    next.focus();
    expect(box).not.toHaveAttribute('tabindex');
    expect(box).not.toHaveAttribute('role');
    expect(box).not.toHaveAttribute('aria-label');
    box.remove();
    next.remove();
  });

  it('keeps focus, the stop and the name when the window loses focus but the box is still active', () => {
    // Switching to another window or tab fires blur on the box while it stays
    // the document's active element; focus comes back to it on return.
    const box = sized(document.createElement('div'), { scrollWidth: 800, clientWidth: 300 });
    document.body.append(box);
    const { ref } = scrollRegion('Wide table');
    ref(box);
    box.focus();

    sized(box, { scrollWidth: 300, clientWidth: 300 });
    ref(box);
    box.dispatchEvent(new FocusEvent('blur'));

    expect(document.activeElement).toBe(box);
    expect(box).toHaveAttribute('tabindex', '-1');
    expect(box).toHaveAttribute('role', 'group');
    expect(box).toHaveAttribute('aria-label', 'Wide table');
    box.remove();
  });

  it('reads focus from the document when a resize observer calls it with entries', () => {
    // The observer passes its entries as the first argument; they must not be
    // taken for "this box has focus".
    const callbacks = [];
    const original = globalThis.ResizeObserver;
    globalThis.ResizeObserver = class {
      constructor(callback) { callbacks.push(callback); }
      observe() {}
      disconnect() {}
    };
    try {
      const box = sized(document.createElement('div'), { scrollWidth: 300, clientWidth: 300 });
      document.body.append(box);
      scrollRegion('Wide table').ref(box);
      expect(callbacks).toHaveLength(1);

      callbacks[0]([{ target: box }]);
      expect(box).not.toHaveAttribute('tabindex');
      expect(box).not.toHaveAttribute('role');
      box.remove();
    } finally {
      globalThis.ResizeObserver = original;
    }
  });

  it('keeps the stop and the name when focus leaves a box that still scrolls', () => {
    const box = sized(document.createElement('div'), { scrollWidth: 800, clientWidth: 300 });
    const next = document.createElement('button');
    document.body.append(box, next);
    scrollRegion('Wide table').ref(box);
    box.focus();
    next.focus();

    expect(box).toHaveAttribute('tabindex', '0');
    expect(box).toHaveAttribute('role', 'group');
    expect(box).toHaveAttribute('aria-label', 'Wide table');
    box.remove();
    next.remove();
  });

  it('notices content added later, without a render or a resize', async () => {
    const box = sized(document.createElement('div'), { scrollHeight: 100, clientHeight: 100 });
    document.body.append(box);
    scrollRegion('Late list').ref(box);
    expect(box).not.toHaveAttribute('tabindex');

    sized(box, { scrollHeight: 900, clientHeight: 100 });
    box.append(document.createElement('p'));
    await new Promise((resolve) => setTimeout(resolve, 0));

    expect(box).toHaveAttribute('tabindex', '0');
    expect(box).toHaveAttribute('aria-label', 'Late list');
    box.remove();
  });
});
