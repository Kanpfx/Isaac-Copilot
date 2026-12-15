import { useTranslation, useLanguage } from '../../i18n'
import { BookOpen, CodeXml, ExternalLink, Image } from 'lucide-react'
import { useState } from 'react'
import { version } from '../../../../package.json'
import { AppMark } from '../../Artwork'

const codeLicense = 'https://github.com/Kanpfx/Isaac-Copilot/blob/main/LICENSE'
const wikiHome = 'https://bindingofisaacrebirth.wiki.gg/'
const wikiCopyright = `${wikiHome}wiki/The_Binding_of_Isaac_Rebirth_Wiki%3ACopyrights`
const wikiLicense = 'https://creativecommons.org/licenses/by-sa/4.0/'

const licenseEntries = [
  {
    Icon: CodeXml,
    zh: {
      title: '项目代码',
      value: 'MIT 许可证',
      description: '适用于本项目的桌面端、后端和 Bridge Mod 源码。',
      href: codeLicense,
    },
    en: {
      title: 'Project code',
      value: 'MIT License',
      description: 'Covers this project’s desktop, backend, and Bridge mod source code.',
      href: codeLicense,
    },
  },
  {
    Icon: BookOpen,
    zh: {
      title: 'Wiki 语料',
      value: 'CC BY-SA 4.0',
      description: '适用于 Wiki 有权授权的内容及本项目对这些内容的改编。',
      href: `${wikiLicense}deed.zh-hans`,
    },
    en: {
      title: 'Wiki content',
      value: 'CC BY-SA 4.0',
      description: 'Covers material the wiki may license and this project’s adaptations of it.',
      href: wikiLicense,
    },
  },
  {
    Icon: Image,
    zh: {
      title: '游戏美术',
      value: '权利归原权利人',
      description: '默认玩家头像裁自原版角色图。',
    },
    en: {
      title: 'Game art',
      value: 'Original rights holders',
      description: 'The default player avatar is cropped from the original character art.',
    },
  },
]

const creditsCopy = {
  zh: {
    thanks: '感谢 The Binding of Isaac: Rebirth Wiki 英文站的编写者、校对者和维护者。',
    eidThanks: '也感谢 External Item Descriptions（EID）提供中文名称参考。',
    home: 'Wiki 首页',
    copyright: 'Wiki 版权说明',
  },
  en: {
    thanks:
      'Thank you to the writers, reviewers, and maintainers of the English-language The Binding of Isaac: Rebirth Wiki.',
    eidThanks:
      'Thanks also to External Item Descriptions (EID) for helping verify Chinese item names.',
    home: 'Wiki home',
    copyright: 'Wiki copyright notice',
  },
}

const sourceGroups = [
  {
    title: '桌面与界面',
    sources: [
      { name: 'Tauri', url: 'https://tauri.app/', license: 'MIT 或 Apache-2.0' },
      { name: 'React', url: 'https://react.dev/', license: 'MIT' },
      { name: 'assistant-ui', url: 'https://www.assistant-ui.com/', license: 'MIT' },
    ],
  },
  {
    title: '后端与存储',
    sources: [
      { name: 'FastAPI', url: 'https://fastapi.tiangolo.com/', license: 'MIT' },
      { name: 'Pydantic AI', url: 'https://pydantic.dev/docs/ai/overview/', license: 'MIT' },
      { name: 'SQLite', url: 'https://www.sqlite.org/copyright.html', license: '公有领域' },
    ],
  },
]

export function SettingsAbout() {
  const t = useTranslation()
  const language = useLanguage()
  const [logError, setLogError] = useState(false)
  return (
    <div className="settings-about">
      <header className="about-product">
        <AppMark />
        <div>
          <h4>{t('撒一把 · Isaac Copilot')}</h4>
          <p className="muted">
            {t('版本 v')}
            {version}
          </p>
        </div>
      </header>

      <section className="about-diagnostics">
        <h4>{t('诊断')}</h4>
        <p className="muted">{t('运行日志仅保存在本机，分享前请检查服务域名和模型名称。')}</p>
        <button
          type="button"
          className="secondary-button"
          onClick={() => {
            setLogError(false)
            void window.desktop.openLogs().catch(() => setLogError(true))
          }}
        >
          {t('打开日志文件夹')}
        </button>
        {logError && <p role="alert">{t('无法打开日志文件夹。')}</p>}
      </section>

      <section className="about-credits" aria-labelledby="about-credits-title">
        <h4 id="about-credits-title">{t('许可与致谢')}</h4>
        <AboutCredits language={language === 'en' ? 'en' : 'zh'} />
        <details className="about-translation" lang={language === 'en' ? 'zh-CN' : 'en'}>
          <summary>{language === 'en' ? '简体中文' : 'English version'}</summary>
          <AboutCredits language={language === 'en' ? 'zh' : 'en'} />
        </details>
      </section>

      <section className="about-sources">
        <h4>{t('主要开源组件与许可')}</h4>
        <div className="about-source-groups">
          {sourceGroups.map(({ title, sources }) => (
            <div key={title}>
              <h5>{t(title)}</h5>
              <ul>
                {sources.map(({ name, url, license }) => (
                  <li key={name}>
                    <a href={url} target="_blank" rel="noreferrer">
                      {name}
                    </a>
                    <span className="about-source-license">{t(license)}</span>
                  </li>
                ))}
              </ul>
            </div>
          ))}
        </div>
      </section>
    </div>
  )
}

function AboutCredits({ language }: { language: 'zh' | 'en' }) {
  const copy = creditsCopy[language]
  return (
    <div className="about-credits-content">
      <div className="about-wiki-credit">
        <p>{copy.thanks}</p>
        <p className="muted">{copy.eidThanks}</p>
        <div className="about-wiki-links">
          <a href={wikiHome} target="_blank" rel="noreferrer">
            {copy.home} <ExternalLink size={13} aria-hidden="true" />
          </a>
          <a href={wikiCopyright} target="_blank" rel="noreferrer">
            {copy.copyright} <ExternalLink size={13} aria-hidden="true" />
          </a>
        </div>
      </div>
      <ul className="about-license-list">
        {licenseEntries.map(({ Icon, [language]: { title, value, description, href } }) => (
          <li key={title}>
            <span className="about-license-icon">
              <Icon size={16} aria-hidden="true" />
            </span>
            <h5>{title}</h5>
            <span className="about-license-value">
              {href ? (
                <a href={href} target="_blank" rel="noreferrer">
                  {value}
                </a>
              ) : (
                value
              )}
            </span>
            <p className="muted">{description}</p>
          </li>
        ))}
      </ul>
    </div>
  )
}
