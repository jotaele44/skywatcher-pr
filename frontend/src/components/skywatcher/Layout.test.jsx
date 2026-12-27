import { afterEach, beforeEach, describe, it, expect, vi } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { axe } from 'vitest-axe';

// The sidebar and the status strip read application data; this test is about
// the frame around them.
vi.mock('./Sidebar', () => ({ default: () => <nav aria-label="Primary">sidebar</nav> }));
// The frame loads the map engine for its map views; jsdom has no WebGL and
// this route is a data-first page that never creates a map.
vi.mock('maplibre-gl', () => ({ default: {}, setWorkerUrl: () => {} }));
vi.mock('maplibre-gl/dist/maplibre-gl.css', () => ({}));
vi.mock('./TopStatusStrip', () => ({ default: () => <div>status</div> }));

import Layout from '@/components/skywatcher/Layout';

function renderLayout() {
  return render(
    <MemoryRouter initialEntries={['/']}>
      <Routes>
        <Route element={<Layout />}>
          <Route path="/" element={<h1>Dashboard</h1>} />
        </Route>
      </Routes>
    </MemoryRouter>,
  );
}

// Newer jsdom answers matchMedia with "no match", which reads as a wide screen.
// These tests start on a phone unless one says otherwise.
const phone = () => ({ matches: true, addEventListener() {}, removeEventListener() {} });

describe('Layout', () => {
  beforeEach(() => vi.stubGlobal('matchMedia', phone));
  afterEach(() => {
    vi.unstubAllGlobals();
    window.localStorage.clear();
  });

  // The toggle holds only an icon. Without a name it was announced as
  // "button", on every route, at every phone width.
  it('names the mobile navigation toggle and reports whether it is open', () => {
    renderLayout();

    const toggle = screen.getByRole('button', { name: 'Open navigation' });
    expect(toggle).toHaveAttribute('aria-expanded', 'false');
    expect(toggle).toHaveAttribute('type', 'button');

    fireEvent.click(toggle);

    expect(screen.getByRole('button', { name: 'Close navigation' })).toHaveAttribute('aria-expanded', 'true');
  });

  it('gives the toggle a 44px target', () => {
    renderLayout();

    expect(screen.getByRole('button', { name: 'Open navigation' })).toHaveClass('h-11', 'w-11');
  });

  it('shows the toggle at every width and remembers the desktop choice', () => {
    vi.stubGlobal('matchMedia', () => ({ matches: false, addEventListener() {}, removeEventListener() {} }));
    try {
      renderLayout();
      // From 768px the panel starts open; hiding it is remembered.
      const toggle = screen.getByRole('button', { name: 'Close navigation' });
      expect(toggle).toHaveAttribute('aria-expanded', 'true');
      fireEvent.click(toggle);
      expect(screen.getByRole('button', { name: 'Open navigation' })).toHaveAttribute('aria-expanded', 'false');
      expect(JSON.parse(window.localStorage.getItem('fd-sidebar:skywatcher-pr')).desktopOpen).toBe(false);
    } finally {
      vi.unstubAllGlobals();
    }
  });

  it('toggles with Ctrl+Backslash', () => {
    renderLayout();

    fireEvent.keyDown(window, { key: '\\', ctrlKey: true });

    expect(screen.getByRole('button', { name: 'Close navigation' })).toHaveAttribute('aria-expanded', 'true');
  });

  it('renders the routed page inside main, with no axe violations in the frame', async () => {
    const { container } = renderLayout();

    expect(screen.getByRole('main')).toContainElement(screen.getByRole('heading', { name: 'Dashboard' }));
    expect(await axe(container)).toHaveNoViolations();
  });
});
