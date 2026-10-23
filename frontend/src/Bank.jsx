import React from 'react';
import { BANK } from './data.js';
import { AlfaMark, Icon } from './ui.jsx';

const navItems = [['home','Главный'],['payments','Платежи'],['heart','Выгода'],['clock','История'],['chat','Чаты']];
function BankNav({ mobile = false }) { return <div className={`bank-navigation ${mobile ? 'mobile-bank-navigation' : ''}`} aria-label="Навигация макета">{navItems.map(([icon, label], i) => <span key={label} className={i === 0 ? 'selected' : ''}><Icon name={icon}/><span>{label}</span></span>)}</div>; }
export function PaymentCard({ large = false, decorative = false }) {
  return <div className={`payment-card ${large ? 'large' : ''}`} aria-hidden={decorative || undefined} aria-label={decorative ? undefined : `Карта, последние цифры ${BANK.card}`}>
    <svg className="card-brand" viewBox="0 0 16 16" fill="currentColor" aria-hidden="true"><path fillRule="evenodd" d="M6 1h4l5 14h-3.8l-.9-3H5.7l-.9 3H1L6 1Zm.7 8h2.6L8 4.9 6.7 9Z"/></svg>
    <span className="card-number">{large ? '••  ' : ''}{BANK.card}</span>
    <span className="card-mir">мир</span>
  </div>;
}
function Profile() { return <div className="bank-profile"><span className="bank-avatar"><Icon name="person"/></span><strong>{BANK.name}</strong><span className="quiet-chevron">›</span></div>; }
function Search() { return <div className="bank-search-row"><div className="bank-search"><Icon name="search"/><span>Поиск</span></div><span className="bank-round"><Icon name="qr"/></span><span className="bank-round"><Icon name="plus"/></span></div>; }
function Account() { return <div className="bank-account"><div><p>Текущий счёт</p><strong>{BANK.balance} ₽</strong></div><PaymentCard/></div>; }
function Entry({ interactive, onOpen, pill = false }) {
  const content = <>{pill && <Icon name="chart"/>}<span>Анализ бизнеса</span></>;
  return interactive ? <button className={`bank-entry is-live ${pill ? 'pill-entry' : ''}`} onClick={onOpen} type="button">{content}<span className="entry-cue" aria-hidden="true">Нажмите здесь</span></button> : <span className={`bank-entry ${pill ? 'pill-entry' : ''}`}>{content}</span>;
}

export function BankSite({ interactive = true, onOpen = () => {} }) {
  return <div className="bank-site" data-bank="site"><aside className="bank-products"><Profile/><h2>Мои продукты</h2><div className="bank-balance"><p>Общий баланс</p><strong>{BANK.balance} ₽</strong><span>›</span></div><h3>Карты <span>⌃</span></h3><Account/><h3>Накопления <span>⌃</span></h3><div className="bank-saving"><p>Накопительный счёт</p><strong>0,00 ₽</strong><span>Деньги под рукой</span></div></aside><section className="bank-site-main"><BankNav/><Search/><section className="bank-for-you"><h2>Для вас</h2><div className="bank-service-grid"><div className="bank-info-card"><Icon name="info"/><h3>Не пропустите<br/>счета на оплату</h3><p>Сообщим о новых начислениях за ЖКУ, налогах и штрафах</p></div><div className="business-entry-card"><Icon name="chart"/><h3>Для бизнес-решений</h3><p>Сводка новостей, риски и возможности для вашей компании</p><Entry interactive={interactive} onOpen={onOpen}/></div></div><h2 className="bank-transfers-title">Быстрые переводы</h2><div className="site-transfer-row"><Transfer icon="phone" title="По номеру телефона"/><Transfer icon="payments" title="Между счетами"/><Transfer icon="person" title="Себе"/></div></section></section></div>;
}
function Transfer({ icon, title }) { return <div className="bank-transfer"><span><Icon name={icon}/></span><p>{title}</p></div>; }
export function BankApp({ interactive = true, onOpen = () => {} }) {
  return <div className="phone-shell"><div className="bank-app" data-theme="dark" data-bank="app"><div className="phone-status" aria-hidden="true"><span>9:41</span><span className="phone-signals"><i className="signal-bars"><b/><b/><b/><b/></i>LTE<i className="battery"/></span></div><div className="app-profile-row"><Profile/><span className="travel-pill">В поездку</span></div><div className="app-accounts"><Account/><div className="app-saving"><p>Накопления <span>До 10,5%</span></p><strong>0 ₽</strong><div>Деньги под рукой</div></div></div><span className="app-drawer-handle" aria-hidden="true"/><section className="app-actions"><Search/><div className="app-action-pills"><Entry interactive={interactive} onOpen={onOpen} pill/><span className="new-product"><Icon name="plus"/>Новый продукт</span></div><h2>Быстрые переводы <span>›</span></h2><div className="app-transfer-row"><Transfer icon="phone" title="По номеру телефона"/><Transfer icon="payments" title="Между счетами"/><Transfer icon="person" title="Себе"/></div><h2>Ваши привилегии <span>›</span></h2><div className="app-offers"><div className="mint-offer"><strong>Альфа-Карта</strong><span>На каждый день</span><span className="offer-red-card" aria-hidden="true"><AlfaMark/></span></div><div className="lavender-offer"><strong>Кэшбэк</strong><span>Предложения для вас</span></div></div></section><BankNav mobile/><span className="phone-home-line" aria-hidden="true"/></div></div>;
}
