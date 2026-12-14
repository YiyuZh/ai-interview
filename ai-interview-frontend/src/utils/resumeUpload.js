// Pure helpers for the resume upload page: parse-quality labels, score
// formatting and user-facing hints when starting an interview fails.

import { buildAiConfigErrorTips } from './aiConfigError'

export function normalizePosition(value) {
  return (value || '').trim().toLowerCase()
}

export function ownershipScore(item) {
  return item?.scope === 'private' ? 1 : 0
}

export function scoreColor(score) {
  if (score >= 7) return '#10b981'
  if (score >= 5) return '#f59e0b'
  return '#ef4444'
}

export function percentText(value) {
  if (typeof value !== 'number') return '-'
  return `${Math.round(value * 100)}%`
}

export function semanticSourceLabel(metrics) {
  if (!metrics) return 'TF-IDF 回退'
  if (metrics.semantic_backend === 'deepseek_embedding') return 'DeepSeek embedding'
  if (metrics.semantic_backend === 'openai_embedding') return 'OpenAI embedding'
  if (String(metrics.embedding_status || '').startsWith('fallback')) return 'TF-IDF 回退'
  return 'TF-IDF'
}

export function parseQualityStatusLabel(status) {
  const map = {
    usable: '可用',
    low_quality: '质量偏低',
    failed: '抽取失败'
  }
  return map[status] || '待确认'
}

export function parseQualityStatusClass(status) {
  if (status === 'usable') return 'ok'
  if (status === 'low_quality') return 'warn'
  if (status === 'failed') return 'bad'
  return 'unknown'
}

export function parseMethodLabel(method) {
  const map = {
    pdfplumber: 'pdfplumber',
    pypdf: 'PyPDF',
    ocr_tesseract: 'OCR'
  }
  return map[method] || method || '-'
}

export function parseMissingFieldLabel(field) {
  const map = {
    contact: '联系方式',
    education: '教育经历',
    projects: '项目经历',
    skills: '技能',
    experience: '工作/实习经历'
  }
  return map[field] || field
}

export function parseQualityWarningLabel(value) {
  const text = String(value || '')
  if (!text) return ''
  if (text.includes('OCR fallback is disabled')) return '文本抽取质量偏低，如是扫描版简历请启用 OCR 或上传文字版 PDF。'
  if (text.includes('Contact information was not detected')) return '未识别到联系方式，不影响面试，但建议检查 PDF 文本是否完整。'
  return text
}

export function buildStartErrorTips(message) {
  const text = (message || '').trim()
  if (!text) return []

  const aiConfigTips = buildAiConfigErrorTips(text)
  if (aiConfigTips.length) return aiConfigTips

  if (text.includes('请求超时') || text.toLowerCase().includes('timeout')) {
    return [
      '多面试官启动可能仍在服务器处理中，请先到工作台查看是否已经生成新的面试记录。',
      '不要连续重复点击开始面试；如果没有新记录，再稍后重试或先关闭多面试官模式。'
    ]
  }

  if (
    text.includes('数据库写入异常') ||
    text.includes('数据库读取或写入异常') ||
    text.includes('数据库迁移') ||
    text.includes('alembic') ||
    text.includes('UndefinedColumn') ||
    text.includes('interview_mode') ||
    text.includes('panel_snapshot') ||
    text.includes('knowledge_base_snapshot')
  ) {
    return [
      '这通常不是 API Key 问题，而是服务器数据库表结构没有跟上最新代码。',
      '请管理员在服务器执行 alembic upgrade head，并查看 docker compose logs --tail=300 app 中第一条数据库异常。'
    ]
  }

  if (text.includes('后端开始面试链路异常') || text.includes('/api/v1/interviews/start')) {
    return [
      '这说明错误发生在开始面试接口内部，不是简历分析本身的问题。',
      '请管理员查看服务器 docker compose logs --tail=300 app 中 /api/v1/interviews/start 附近的第一条异常。'
    ]
  }

  if (text.includes('API Key') || text.includes('API Token')) {
    return [
      '先在当前页面点一次“检测连接”，确认你选择的服务商和模型真的可用。',
      '如果检测失败，请去个人设置更新 API Key，或切换到另一个可用模型后再试。'
    ]
  }

  if (text.includes('Base URL') || text.includes('模型名') || text.includes('请求参数错误')) {
    return [
      '当前模型配置看起来不可用，请先检查模型名是否准确。',
      '如果你自定义了 Base URL，建议先恢复为官方默认地址后再测试。'
    ]
  }

  if (text.includes('连接') || text.includes('稍后重试')) {
    return [
      '这通常是模型服务临时不可用或响应不稳定，建议先点“检测连接”。',
      '如果你连续失败，可以切换到同服务商下的另一个模型再开始面试。'
    ]
  }

  if (text.includes('简历解析结果异常') || text.includes('简历解析结果为空')) {
    return [
      '这份简历的结构化结果可能异常，建议重新上传并重新解析一次。',
      '如果还是复现，请更换模型后重试，便于区分是数据问题还是模型返回问题。'
    ]
  }

  if (text.includes('缺少技能') || text.includes('缺少项目') || text.includes('缺少经历')) {
    return [
      '这通常是 PDF 文本抽取或结构化解析不完整导致的，不代表简历内容一定不存在。',
      '建议先查看上方“解析质量诊断”的待补字段；如果是扫描版简历，请上传文字版 PDF 或启用 OCR 后重试。'
    ]
  }

  if (text.includes('简历尚未解析完成')) {
    return [
      '简历还没有真正进入 completed 状态，请稍等几秒后重新点击开始面试。',
      '如果长时间不完成，请先回到上传页查看解析状态或失败原因。'
    ]
  }

  if (text.includes('岗位画像') || text.includes('知识库')) {
    return [
      '先改成“不使用岗位画像”再试一次，确认是否是岗位画像状态或权限问题。',
      '如果不使用岗位画像可以开始面试，再回头检查这份岗位画像是否已停用或不可见。'
    ]
  }

  if (text.includes('题目生成数量不足') || text.includes('题目生成失败')) {
    return [
      '当前模型没有稳定返回足够题目，建议先切换模型再试。',
      '也可以先把题目数量调低，或关闭“多面试官协同模式”后再验证一次。'
    ]
  }

  return [
    '建议先点“检测连接”确认当前服务商和模型可用。',
    '如果仍失败，请记录这条错误信息，便于后续继续定位开始面试链路。'
  ]
}
