import React from 'react';
import { TEAM } from './data.js';
import { FittedPreview, Header, Tilt } from './ui.jsx';
import { BankApp, BankSite, PaymentCard } from './Bank.jsx';

export function TeamPage() {
  return <>
    <Header route="team"/>
    <main className="team-page page-arrive" tabIndex={-1}>
      <section className="team-hero">
        <div className="hero-copy">
          <div className="hero-caption"><p className="hero-eyebrow">Решение кейса Хакатон Альфа<br/>«Новостная аналитика для принятия бизнес-решений» от команды</p></div>
          <h1><span>Весьма</span><span>крутые парни</span></h1>
          <p className="hero-description">Новости, риски и возможности для вашей компании.<br className="desktop-break"/> Прямо в Альфе.</p>
          <section className="hero-team" aria-labelledby="team-heading">
            <h2 id="team-heading" className="visually-hidden">Команда</h2>
            <div className="team-member-list">
              {TEAM.members.map(({ name, role }, index) => <div className="team-person" key={name} style={{ '--person-index': index }}>
                <h3>{name}</h3>
                <p className="team-person-role">{role}</p>
              </div>)}
            </div>
          </section>
          <a href="#choose" className="button primary hero-cta">Посмотреть проект</a>
        </div>
        <Tilt className="hero-art">
          <div className="hero-art-inner" aria-hidden="true">
            <div className="hero-lilac-disc"/>
            <div className="hero-card-float"><PaymentCard large decorative/></div>
            <div className="hero-report">
              <span className="report-paper-label">Анализ бизнеса</span>
              <strong>Сводка<br/>новостей</strong>
              <span className="paper-line"/><span className="paper-line short"/>
              <div><span>Риски</span><span>Возможности</span></div>
            </div>
          </div>
        </Tilt>
      </section>
    </main>
    <footer className="main-footer"><span>{TEAM.name}<i className="brand-dot"/></span><span>Анализ бизнеса · 2026</span></footer>
  </>;
}

export function ChoosePage() {
  return <>
    <Header route="choose"/>
    <main className="choose-page page-arrive" tabIndex={-1}>
      <a className="text-back" href="#team">Назад к команде</a>
      <div className="choose-heading"><h1>Где вам удобнее?</h1><p>Откройте «Анализ бизнеса» в приложении или на сайте Альфы.</p></div>
      <div className="device-choices">
        <a href="#app" className="device-choice app-choice">
          <div className="choice-copy"><span>В приложении</span><h2>Приложение Альфы</h2><p>Сводка и уточнения на вашем телефоне</p></div>
          <Tilt className="choice-art"><div className="choice-phone-preview" aria-hidden="true"><BankApp interactive={false}/></div></Tilt>
          <span className="choice-link">Открыть приложение <span>→</span></span>
        </a>
        <a href="#site" className="device-choice site-choice">
          <div className="choice-copy"><span>На сайте</span><h2>Альфа-Онлайн</h2><p>Полная картина на большом экране</p></div>
          <Tilt className="choice-art site-choice-art">
            <FittedPreview>
              <div className="choice-browser-preview">
                <div className="mini-browser-bar"><i/><i/><i/><span>Альфа-Онлайн</span></div>
                <BankSite interactive={false}/>
              </div>
            </FittedPreview>
          </Tilt>
          <span className="choice-link">Открыть Альфа-Онлайн <span>→</span></span>
        </a>
      </div>
    </main>
  </>;
}

export function BankPage({ mode, onOpen }) {
  return <>
    <Header route={mode}/>
    <main className={`bank-stage ${mode}-stage page-arrive`} tabIndex={-1}>
      <div className="bank-stage-toolbar">
        <a href="#choose" className="text-back">Выбор формата</a>
        <span>{mode === 'app' ? 'Приложение Альфы' : 'Альфа-Онлайн'}</span>
        <a href={`#${mode === 'app' ? 'site' : 'app'}`} className="format-other">{mode === 'app' ? 'Посмотреть на сайте' : 'Посмотреть в приложении'}</a>
      </div>
      <p className="bank-entry-prompt">Начните с кнопки «Анализ бизнеса»</p>
      {mode === 'app' ? <BankApp onOpen={onOpen}/> : <BankSite onOpen={onOpen}/>}
    </main>
  </>;
}
