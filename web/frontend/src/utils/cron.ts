/**
 * 把 5 段 cron 表达式转成中文描述。
 *
 * 5 段格式：分 时 日 月 周
 *   - 分：0-59
 *   - 时：0-23
 *   - 日：1-31
 *   - 月：1-12
 *   - 周：0-6（0/7 = 周日）
 *
 * 支持的语法：
 *   - 数字：5
 *   - 通配符：星号
 *   - 列表：1,3,5
 *   - 步长：星号斜杠N（如 星号/15 表示每 15 分钟）
 *   - 范围：1-5
 *
 * 不支持的语法（如 L / W / 井号）直接 fallback 到原始表达式。
 *
 * 设计取舍：只覆盖 AI 在 add_scheduled_job 里最可能产出的几种模式，
 * 不追求 100% 等价于 cron-parser 的解析能力，能读懂常见 90% 场景就够。
 */
const WEEKDAYS = ['周日', '周一', '周二', '周三', '周四', '周五', '周六']

function pad2(n: number): string {
  return n < 10 ? `0${n}` : String(n)
}

/** 把"分 时"格式化成 HH:MM */
function formatTime(hour: number, minute: number): string {
  return `${pad2(hour)}:${pad2(minute)}`
}

interface ParsedPart {
  kind: 'every' | 'every-n' | 'specific' | 'list' | 'range' | 'star'
  values: number[]
  step?: number
}

/** 解析单段 cron */
function parsePart(expr: string): ParsedPart {
  if (expr === '*') return { kind: 'star', values: [] }

  // 步长：星号/N 或 M/N
  const stepMatch = expr.match(/^\*\/(\d+)$|^(\d+)\/(\d+)$/)
  if (stepMatch) {
    const step = parseInt(stepMatch[1] || stepMatch[3], 10)
    const start = stepMatch[2] ? parseInt(stepMatch[2], 10) : 0
    return { kind: 'every-n', values: [start], step }
  }

  // 列表：1,3,5
  if (expr.includes(',')) {
    const values = expr.split(',').map((x) => parseInt(x, 10)).filter((x) => !isNaN(x))
    return { kind: 'list', values }
  }

  // 范围：1-5
  const rangeMatch = expr.match(/^(\d+)-(\d+)$/)
  if (rangeMatch) {
    const start = parseInt(rangeMatch[1], 10)
    const end = parseInt(rangeMatch[2], 10)
    const values: number[] = []
    for (let i = start; i <= end; i++) values.push(i)
    return { kind: 'range', values }
  }

  // 单个数字
  const n = parseInt(expr, 10)
  if (!isNaN(n)) return { kind: 'specific', values: [n] }

  return { kind: 'star', values: [] } // 兜底当星号
}

function composeBase(dayPart: string, monthPart: string, weekPart: string): string {
  if (!dayPart && !monthPart && !weekPart) return '每天'
  const parts: string[] = []
  if (monthPart) parts.push(monthPart)
  if (dayPart) parts.push(dayPart)
  if (weekPart) parts.push(weekPart)
  return parts.join(' ')
}

/**
 * 主函数：cron 表达式 → 中文描述
 * 例：
 *   "0 9 * * *"        → "每天 09:00 执行"
 *   "星号/30 * * * *"  → "每 30 分钟执行一次"
 *   "0 9 * * 1"        → "每周一 09:00 执行"
 *   "0 9,18 * * *"     → "每天 09:00、18:00 执行"
 *   "0 0 1 * *"        → "每月 1 号 00:00 执行"
 *   "0 0 1 1 *"        → "每年 1 月 1 日 00:00 执行"
 */
export function cronToText(cron: string): string {
  if (!cron) return ''
  const parts = cron.trim().split(/\s+/)
  if (parts.length !== 5) return cron

  const [minP, hourP, dayP, monthP, weekP] = parts
  const min = parsePart(minP)
  const hour = parsePart(hourP)
  const day = parsePart(dayP)
  const month = parsePart(monthP)
  const week = parsePart(weekP)

  let weekPart = ''
  if (week.kind === 'specific') {
    weekPart = `每${WEEKDAYS[week.values[0] % 7]}`
  } else if (week.kind === 'list') {
    weekPart = '每' + week.values.map((w) => WEEKDAYS[w % 7]).join('、')
  } else if (week.kind === 'range') {
    weekPart = `每周${WEEKDAYS[week.values[0] % 7]}至${WEEKDAYS[week.values[week.values.length - 1] % 7]}`
  }

  let monthPart = ''
  if (month.kind === 'specific') {
    monthPart = `${month.values[0]} 月`
  } else if (month.kind === 'list') {
    monthPart = month.values.join('/') + ' 月'
  }

  let dayPart = ''
  if (day.kind === 'specific') {
    dayPart = `${day.values[0]} 号`
  } else if (day.kind === 'list') {
    dayPart = day.values.join('/') + ' 号'
  }

  if (min.kind === 'every-n' && hour.kind === 'star') {
    const step = min.step as number
    if (day.kind === 'star' && month.kind === 'star' && week.kind === 'star') {
      return `每 ${step} 分钟执行一次`
    }
    return `${composeBase(dayPart, monthPart, weekPart)} 每 ${step} 分钟执行`
  }
  if (hour.kind === 'every-n' && min.kind === 'specific') {
    const step = hour.step as number
    return `${composeBase(dayPart, monthPart, weekPart)} 每 ${step} 小时在第 ${min.values[0]} 分执行`
  }
  if (hour.kind === 'every-n' && min.kind === 'star') {
    const step = hour.step as number
    return `${composeBase(dayPart, monthPart, weekPart)} 每 ${step} 小时执行一次`
  }

  if (hour.kind === 'star' && min.kind === 'specific') {
    return `${composeBase(dayPart, monthPart, weekPart)} 每小时第 ${min.values[0]} 分执行`
  }
  if (hour.kind === 'star' && min.kind === 'every-n') {
    return `${composeBase(dayPart, monthPart, weekPart)} 每小时每 ${min.step} 分钟执行`
  }

  if (hour.kind === 'list' && (min.kind === 'specific' || min.kind === 'star')) {
    const minute = min.kind === 'specific' ? min.values[0] : 0
    const times = hour.values.map((h) => formatTime(h, minute)).join('、')
    const base = composeBase(dayPart, monthPart, weekPart)
    return `${base} ${times} 执行`
  }

  if (hour.kind === 'specific' && (min.kind === 'specific' || min.kind === 'star')) {
    const h = hour.values[0]
    const m = min.kind === 'specific' ? min.values[0] : 0
    const time = formatTime(h, m)
    const base = composeBase(dayPart, monthPart, weekPart)
    return `${base} ${time} 执行`.trim()
  }

  return cron
}
