export const TEAM = Object.freeze({
  name: 'Весьма крутые парни',
  members: [
    { name: 'Терещенко Савелий', role: 'Frontend' },
    { name: 'Кудинов Павел', role: 'ML/DS Engineer · Backend' },
    { name: 'Леваненко-Каширский Матвей', role: 'DevOps · Backend · Системный архитектор' },
    { name: 'Марков Евгений', role: 'ML/DS Engineer' }
  ]
});
export const BANK = Object.freeze({ name: 'Павел', balance: '67 000,00', card: '0000' });

export function readRoute(location) {
  const hash = location.hash.replace(/^#\/?/, '');
  if (['team', 'choose', 'app', 'site', 'analysis'].includes(hash)) return hash;
  if (['analysis-app', 'analysis-site'].includes(hash)) return 'analysis';
  const params = new URLSearchParams(location.search);
  return /\/analysis(?:\.html)?\/?$/.test(location.pathname) || params.get('embed') === '1' ? 'analysis' : 'team';
}
export function readEntryMode(location) {
  const hashMode = location.hash.match(/^#analysis-(app|site)$/)?.[1];
  if (hashMode) return hashMode;
  const from = new URLSearchParams(location.search).get('from');
  return ['app', 'site'].includes(from) ? from : null;
}
