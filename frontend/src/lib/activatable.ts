import type { KeyboardEvent } from 'react';

/** Props that make a clickable row or card work from the keyboard too. */
export const activatable = (open: () => void) => ({
  onClick: open,
  tabIndex: 0,
  onKeyDown: (e: KeyboardEvent) => {
    // Ignore keys bubbling up from buttons and links inside the row.
    if (e.target !== e.currentTarget || (e.key !== 'Enter' && e.key !== ' ')) return;
    e.preventDefault();
    open();
  },
});
