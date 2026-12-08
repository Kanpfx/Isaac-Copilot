import { BookOpen, ExternalLink } from 'lucide-react'
import { version } from '../../../../package.json'
import { AppMark } from '../../Artwork'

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
  return (
    <div className="settings-about">
      <header className="about-product">
        <AppMark />
        <div>
          <h4>撒一把 · Isaac Copilot</h4>
          <p className="muted">版本 v{version} · 项目代码 MIT 许可</p>
        </div>
      </header>

      <section className="about-wiki">
        <span className="about-wiki-icon">
          <BookOpen size={19} aria-hidden="true" />
        </span>
        <div>
          <h4>特别感谢《以撒的结合》中文 Wiki</h4>
          <p>
            感谢 Wiki 的编写者、校对者和维护者。项目在资料组织和引用格式上受到中文 Wiki 的启发。
            本仓库及发布安装包不包含或分发中文 Wiki 数据及其衍生知识库。
          </p>
          <div className="about-wiki-links">
            <a href="https://isaac.huijiwiki.com/" target="_blank" rel="noreferrer">
              访问中文 Wiki <ExternalLink size={13} aria-hidden="true" />
            </a>
            <a
              href="https://isaac.huijiwiki.com/wiki/Project:著作权声明和分享协议"
              target="_blank"
              rel="noreferrer"
            >
              著作权声明和分享协议
            </a>
          </div>
        </div>
      </section>

      <section className="about-sources">
        <h4>主要开源组件与许可</h4>
        <div className="about-source-groups">
          {sourceGroups.map(({ title, sources }) => (
            <div key={title}>
              <h5>{title}</h5>
              <ul>
                {sources.map(({ name, url, license }) => (
                  <li key={name}>
                    <a href={url} target="_blank" rel="noreferrer">
                      {name}
                    </a>
                    <span className="about-source-license">{license}</span>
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
