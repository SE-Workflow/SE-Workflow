import { useEffect } from 'react'

interface Props {
  open: boolean
  onClose: () => void
}

const GLOSSARY: Array<{
  title: string
  items: Array<[term: string, description: string]>
}> = [
  {
    title: '核心名词',
    items: [
      ['任务（T01、T02…）', '项目里要完成的一件具体工作。'],
      ['角色 / Agent', '负责执行任务的人或系统，如产品经理、后端开发。'],
      ['依赖', '一个任务必须等另一个做完才能开始，就像先打地基再盖楼。'],
      [
        '关键链',
        '从实际排期反推的一串“卡住开始时间”的约束（依赖、交接、同 Agent 资源）。它和总工期一样长；任何一个环节延迟，整个项目就会延迟。',
      ],
      [
        '关键链（HEFT）',
        '在真实 Agent 并发与资源约束下，决定最终工期的任务链，可能包含“等资源/等槽位”的等待；它与只按工作量算出的 CPM 关键路径不一定相同。',
      ],
      [
        'CPM 关键路径',
        '只按工作量算出的理想最长路径，不考虑资源与效率差异；用于结构分析和浮动计算，不能直接当作可拖天数。',
      ],
      [
        '波次 / 阶段',
        '把任务按依赖分成的同层批次。同层只代表“没有硬依赖”，能不能同时做要看 Agent 容量与实际排期。',
      ],
      [
        '工作日（人天）',
        '一个人工作一天的工作量；HEFT 区间还会除以 Agent 效率。',
      ],
    ],
  },
  {
    title: '缓冲分析里的字母',
    items: [
      ['ES / EF', 'CPM 理想的最早开始 / 最早完成时间。'],
      ['LS / LF', 'CPM 理想的最晚开始 / 最晚完成而不影响工期的时间。'],
      [
        'TF 总缓冲',
        'CPM 下最多能拖多久而不影响总工期；不含资源等待，不能直接当作实际可拖天数。',
      ],
      [
        '实际自由缓冲',
        '在已经排好的 HEFT 计划里，不推后任何后继任务还能拖多久。',
      ],
      ['截止余量', '任务截止期减实际完成时间；负数就是已经逾期。'],
    ],
  },
  {
    title: '质量指标里的词',
    items: [
      [
        '利用率',
        '角色真正有任务在跑的时间占比；只在承接了任务的角色间求平均，闲置角色单列。',
      ],
      [
        '负载均衡（CV / 基尼系数）',
        '衡量承接任务的角色忙闲是否平均，数字越小越均衡；含闲置角色的 CV 只作审计参考。',
      ],
      [
        '健康度',
        '综合在岗利用率、在岗均衡与并发利用给出的 0–1 评分，越高整体越理想。',
      ],
    ],
  },
]

export function ScheduleReportHelp({ open, onClose }: Props) {
  useEffect(() => {
    if (!open) return undefined
    function onKeyDown(event: KeyboardEvent) {
      if (event.key === 'Escape') onClose()
    }
    document.addEventListener('keydown', onKeyDown)
    return () => document.removeEventListener('keydown', onKeyDown)
  }, [onClose, open])

  return (
    <div
      className={`modal-mask${open ? ' show' : ''}`}
      id="helpMask"
      onClick={(event) => {
        if (event.target === event.currentTarget) onClose()
      }}
    >
      <div className="modal">
        <button
          type="button"
          className="modal-close"
          id="helpClose"
          onClick={onClose}
        >
          ×
        </button>
        <h2>使用帮助与名词解释</h2>
        <p className="modal-sub">
          这份报告回答四件事：项目要做哪些任务、谁来做、按什么顺序、多久能完成。
          下面用大白话解释常见名词。
        </p>
        {GLOSSARY.map((group) => (
          <div key={group.title}>
            <h4>{group.title}</h4>
            {group.items.map(([term, description]) => (
              <div className="gloss-item" key={term}>
                <b>{term}</b>：{description}
              </div>
            ))}
          </div>
        ))}
      </div>
    </div>
  )
}
