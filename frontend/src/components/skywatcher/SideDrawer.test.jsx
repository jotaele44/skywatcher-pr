import { describe, it, expect, vi } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';

import SideDrawer from '@/components/skywatcher/SideDrawer';

describe('SideDrawer', () => {
  it('names its close button after the drawer it closes', () => {
    const onClose = vi.fn();
    render(<SideDrawer open onClose={onClose} title="Aircraft profile not found" />);

    const close = screen.getByRole('button', { name: 'Close Aircraft profile not found' });
    fireEvent.click(close);
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it('falls back to a generic name when the title is not text', () => {
    render(<SideDrawer open onClose={() => {}} title={<span>N123AB</span>} />);

    expect(screen.getByRole('button', { name: 'Close details' })).toBeInTheDocument();
  });

  it('closes on Escape', () => {
    const onClose = vi.fn();
    render(<SideDrawer open onClose={onClose} title="Route segment" />);

    fireEvent.keyDown(window, { key: 'Escape' });
    expect(onClose).toHaveBeenCalledTimes(1);
  });
});
