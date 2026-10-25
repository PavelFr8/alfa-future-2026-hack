// Карточка источника по нажатию на сноску [n]. Одна на страницу; на телефоне — лист снизу.

import { h, safeUrl } from './dom.js';
import { formatDay } from './format.js';
import { icon } from './icons.js';

const GAP = 8;
const MARGIN = 16;
let current = null;

export function showSource(anchor, source, number) {
  const sameAnchor = current?.anchor === anchor;
  closeSource();
  if (sameAnchor) return;

  const url = safeUrl(source.url);
  const card = h('div', { class: 'source-card', role: 'dialog', 'aria-label': `Источник ${number}` },
    h('p', { class: 'source-card__meta' },
      h('span', { class: 'source-card__number' }, String(number)),
      [source.publisher || source.domain, source.date_label || (source.published_at ? formatDay(source.published_at) : '')]
        .filter(Boolean).join(' · ')),
    h('p', { class: 'source-card__title' }, source.title),
    url
      ? h('a', { class: 'source-card__link', href: url, target: '_blank', rel: 'noopener noreferrer' },
        'Открыть источник', icon('external'))
      : null);
  const backdrop = h('div', { class: 'source-card__backdrop', onClick: () => closeSource() });
  document.body.append(backdrop, card);
  anchor.setAttribute('aria-expanded', 'true');
  place(card, anchor);
  card.querySelector('a')?.focus({ preventScroll: true });

  const onKey = (event) => {
    if (event.key === 'Escape') closeSource({ returnFocus: true });
  };
  const onOutside = (event) => {
    if (!card.contains(event.target) && event.target !== anchor && !anchor.contains(event.target)) closeSource();
  };
  const onMove = () => closeSource();
  document.addEventListener('keydown', onKey);
  document.addEventListener('pointerdown', onOutside, true);
  window.addEventListener('resize', onMove);
  document.addEventListener('scroll', onMove, true);
  current = {
    anchor,
    remove() {
      card.remove();
      backdrop.remove();
      anchor.setAttribute('aria-expanded', 'false');
      document.removeEventListener('keydown', onKey);
      document.removeEventListener('pointerdown', onOutside, true);
      window.removeEventListener('resize', onMove);
      document.removeEventListener('scroll', onMove, true);
    },
  };
}

export function closeSource({ returnFocus = false } = {}) {
  if (!current) return;
  const { anchor } = current;
  current.remove();
  current = null;
  if (returnFocus) anchor.focus();
}

// На широком экране карточка встаёт под сноской, на телефоне её прижимает к низу CSS.
function place(card, anchor) {
  if (window.matchMedia('(max-width: 640px)').matches) return;
  const box = anchor.getBoundingClientRect();
  const width = card.offsetWidth;
  const height = card.offsetHeight;
  const left = Math.min(Math.max(MARGIN, box.left + box.width / 2 - width / 2), window.innerWidth - width - MARGIN);
  const below = box.bottom + GAP + height <= window.innerHeight - MARGIN;
  const top = below ? box.bottom + GAP : Math.max(MARGIN, box.top - GAP - height);
  card.style.left = `${left}px`;
  card.style.top = `${top}px`;
}
