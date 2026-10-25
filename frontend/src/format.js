// Числа, даты и длительности по-русски. Время — московское: так считает банк и сводка.
const TIME_ZONE = 'Europe/Moscow';

const dayMonth = new Intl.DateTimeFormat('ru-RU', { day: 'numeric', month: 'long', timeZone: TIME_ZONE });
const dayMonthShort = new Intl.DateTimeFormat('ru-RU', { day: 'numeric', month: 'short', timeZone: TIME_ZONE });
const weekday = new Intl.DateTimeFormat('ru-RU', { weekday: 'long', timeZone: TIME_ZONE });
const numbers = new Intl.NumberFormat('ru-RU');
const hoursMinutes = new Intl.DateTimeFormat('ru-RU', { hour: '2-digit', minute: '2-digit', timeZone: TIME_ZONE });
const calendarDay = new Intl.DateTimeFormat('en-CA', {
  year: 'numeric', month: '2-digit', day: '2-digit', timeZone: TIME_ZONE,
});
const hourOfDay = new Intl.DateTimeFormat('en-GB', { hour: 'numeric', hourCycle: 'h23', timeZone: TIME_ZONE });

export function plural(number, one, few, many) {
  const rest = Math.abs(number) % 100;
  if (rest >= 11 && rest <= 19) return many;
  if (rest % 10 === 1) return one;
  if (rest % 10 >= 2 && rest % 10 <= 4) return few;
  return many;
}

export function count(number, one, few, many) {
  return `${number} ${plural(number, one, few, many)}`;
}

export function inOutlets(number) {
  return `в ${number} ${plural(number, 'издании', 'изданиях', 'изданиях')}`;
}

export function formatDay(value) {
  return dayMonth.format(new Date(value));
}

// «пятница, 23 октября» — для подсказки графика: по дню недели видно, почему провал.
export function formatWeekdayDay(value) {
  return `${weekday.format(new Date(value))}, ${formatDay(value)}`;
}

// «20 окт.» — для подписей оси времени.
export function formatShortDay(value) {
  return dayMonthShort.format(new Date(value));
}

// «2 324» — с пробелом между разрядами.
export function formatNumber(value) {
  return numbers.format(value);
}

const oneDecimal = new Intl.NumberFormat('ru-RU', { maximumFractionDigits: 1 });

// «39,8 млрд ₽», «760 млн ₽» — выручка компаний.
export function formatRubles(value) {
  if (value >= 1e9) return `${oneDecimal.format(value / 1e9)} млрд ₽`;
  if (value >= 1e6) return `${oneDecimal.format(value / 1e6)} млн ₽`;
  return `${numbers.format(value)} ₽`;
}

// «17%», а совсем малую долю — «меньше 1%»: «0%» читается как «нет вовсе».
export function formatShare(value) {
  return value < 0.005 ? 'меньше 1%' : `${Math.round(value * 100)}%`;
}

// Календарный день по Москве: «2026-10-20».
export function moscowDay(value) {
  return calendarDay.format(new Date(value));
}

export function formatTime(value) {
  return hoursMinutes.format(new Date(value));
}

function daysBetween(value, now) {
  const day = (date) => Date.parse(calendarDay.format(date));
  return Math.round((day(now) - day(new Date(value))) / 86_400_000);
}

// «Сегодня», «Вчера» или «20 октября» — для истории и подписей.
export function formatRelativeDay(value, now = new Date()) {
  const days = daysBetween(value, now);
  if (days === 0) return 'Сегодня';
  if (days === 1) return 'Вчера';
  return formatDay(value);
}

export function formatDateTime(value, now = new Date()) {
  return `${formatRelativeDay(value, now)}, ${formatTime(value)}`;
}

export function formatAgo(value, now = new Date()) {
  const minutes = Math.round((now - new Date(value)) / 60_000);
  if (minutes < 1) return 'только что';
  if (minutes < 60) return `${count(minutes, 'минуту', 'минуты', 'минут')} назад`;
  const hours = Math.round(minutes / 60);
  if (hours < 24) return `${count(hours, 'час', 'часа', 'часов')} назад`;
  return formatDateTime(value, now);
}

// Длительность шага: «0,4 с», «12 с», «1 мин 05 с».
export function formatDuration(ms) {
  if (ms < 1000) return `${(ms / 1000).toFixed(1).replace('.', ',')} с`;
  const seconds = Math.round(ms / 1000);
  if (seconds < 60) return `${seconds} с`;
  const minutes = Math.floor(seconds / 60);
  return `${minutes} мин ${String(seconds % 60).padStart(2, '0')} с`;
}

// Секундомер в шапке цепочки: «0:07», «1:42».
export function formatClock(ms) {
  const seconds = Math.max(0, Math.floor(ms / 1000));
  return `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, '0')}`;
}

export function initials(name) {
  return name.split(/\s+/).filter(Boolean).slice(0, 2).map((part) => part[0].toUpperCase()).join('');
}

export function greeting(now = new Date()) {
  const hour = Number(hourOfDay.format(now));
  if (hour < 5) return 'Доброй ночи';
  if (hour < 12) return 'Доброе утро';
  if (hour < 18) return 'Добрый день';
  return 'Добрый вечер';
}
