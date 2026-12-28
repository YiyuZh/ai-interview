// Pure helpers for the interview page: round summaries, score labels and
// sanitising model output before it is shown to the candidate.

export function formatScoreText(value) {
  if (value === null || value === undefined || value === '') return '-/10'
  const score = Number(value)
  return Number.isFinite(score) ? `${score.toFixed(1)}/10` : `${value}/10`
}

export function evaluationQualityLabel(value) {
  const map = {
    high: '高质量评分',
    repaired: 'JSON 修复后评分',
    degraded: '保守兜底评分'
  }
  return map[value] || '评分状态待确认'
}

export function canRetryRound(item) {
  return item?.evaluationQuality === 'degraded' && Number.isInteger(Number(item.questionIndex))
}

export function normalizeRoundSummary(data, { panelMode = false } = {}) {
  if (!data) return null

  const moderator = data.moderator || {}
  const metadata = data.metadata || {}
  const panelViews = Array.isArray(data.panel_views) ? data.panel_views : []
  const followups = moderator.selected_followups || data.selected_followups || []
  const sliceIds = metadata.retrieved_slice_ids || data.used_slice_ids || []
  const roundEvidenceSummary = Array.isArray(data.evidence_summary) ? data.evidence_summary : []
  const unresolvedGaps = Array.isArray(data.unresolved_gaps) ? data.unresolved_gaps : []
  const evidenceStrengthDelta = Array.isArray(data.evidence_strength_delta) ? data.evidence_strength_delta : []
  const claimConfidenceChange = Array.isArray(data.claim_confidence_change) ? data.claim_confidence_change : []
  const questionTargetEvidence = Array.isArray(data.question_target_evidence) ? data.question_target_evidence : []
  const nextBestFollowup =
    data.next_best_followup && typeof data.next_best_followup === 'object' ? data.next_best_followup : null
  const rubricChecklist = Array.isArray(data.rubric_checklist)
    ? data.rubric_checklist
    : Array.isArray(data.evaluation?.rubric_checklist)
      ? data.evaluation.rubric_checklist
      : []
  const coveredPoints = Array.isArray(data.covered_points)
    ? data.covered_points
    : Array.isArray(data.evaluation?.covered_points)
      ? data.evaluation.covered_points
      : []
  const missedPoints = Array.isArray(data.missed_points)
    ? data.missed_points
    : Array.isArray(data.evaluation?.missed_points)
      ? data.evaluation.missed_points
      : []
  const actionableTip = data.actionable_tip || data.evaluation?.actionable_tip || ''
  const newlyCoveredPoints = Array.isArray(data.newly_covered_points) ? data.newly_covered_points : []
  const points = []

  panelViews.slice(0, 3).forEach(item => {
    if (!item || typeof item !== 'object' || !item.summary) return
    points.push(`${item.title || item.role || '协同视角'}：${item.summary}`)
  })

  if (followups.length) {
    points.push(`建议追问：${followups.slice(0, 2).join('；')}`)
  }
  if (sliceIds.length) {
    points.push(`参考切片：#${sliceIds.slice(0, 4).join(' / #')}`)
  }
  const evidenceSummary = Array.isArray(data.evidence_summary) ? data.evidence_summary : []
  evidenceSummary.slice(0, 2).forEach(item => {
    if (item) points.push(`训练依据：${item}`)
  })
  if (nextBestFollowup?.question) {
    points.push(`下一步：${nextBestFollowup.question}`)
  }
  if (!points.length) {
    points.push('本轮回答已完成多视角内部评估，结果会汇总到最终报告。')
  }

  return {
    questionIndex: data.question_index ?? data.questionIndex ?? null,
    questionText: data.question_text || data.questionText || '',
    feedback: data.feedback || moderator.reasoning_summary || '',
    score: data.score ?? null,
    previousScore: data.previous_score ?? data.previousScore ?? null,
    scoreDelta: data.score_delta ?? data.scoreDelta ?? null,
    redoCount: Number(data.redo_count ?? data.redoCount ?? 0),
    rubricChecklist: rubricChecklist.slice(0, 6),
    coveredPoints: coveredPoints.slice(0, 5),
    missedPoints: missedPoints.slice(0, 5),
    newlyCoveredPoints: newlyCoveredPoints.slice(0, 5),
    actionableTip,
    evaluationMode: data.evaluation_mode || data.evaluationMode || data.evaluation?.evaluation_mode || '',
    evaluationQuality:
      data.evaluation_quality ||
      data.evaluationQuality ||
      data.evaluation?.evaluation_quality ||
      metadata.evaluation_quality ||
      (data.fallback_reason ? 'degraded' : ''),
    fallbackReason: data.fallback_reason || metadata.fallback_reason || '',
    answerMemorySummary: data.answer_memory_summary || data.answerMemorySummary || '',
    modeLabel: panelMode ? '证据追问闭环' : '单面试官闭环',
    questionTargetGap: data.question_target_gap || '',
    questionTargetEvidence: questionTargetEvidence.slice(0, 4),
    questionReason: data.question_reason || '',
    unresolvedGaps: unresolvedGaps.slice(0, 4),
    evidenceStrengthDelta: evidenceStrengthDelta.slice(0, 4),
    claimConfidenceChange: claimConfidenceChange.slice(0, 3),
    nextBestFollowup,
    blueprintEvidenceSummary: roundEvidenceSummary.slice(0, 2),
    points
  }
}

export function formatDeltaLabel(delta) {
  const map = {
    strengthened: '已补强',
    increased: '明显增强',
    weakened: '仍然偏弱',
    insufficient: '证据不足',
    unchanged: '变化有限'
  }
  return map[delta] || '变化有限'
}

export function formatConfidenceLevel(level) {
  const map = {
    direct: 'direct',
    indirect: 'indirect',
    claimed_only: 'claimed_only',
    missing: 'missing',
    high: 'high',
    medium: 'medium',
    low: 'low',
    unknown: 'unknown'
  }
  return map[level] || 'unknown'
}

export function hasInternalPromptLeak(text) {
  const value = String(text || '')
  return /Blueprint\s+priority|blueprint[_\s-]*track|blueprint[_\s-]*priority|role[_\s-]*calibration|Assess\s+boundary|Place\s+the\s+candidate|Question\s+plan|Question\s+reason|Question\s+target\s+gap|Evaluation\s+focus|Interview\s+routing\s+context|Interview\s+blueprint|Internal\s+panel|Internal\s+roles|Moderator\s+name|Plan\s*#|Lead\s+role|Support\s+roles|Requirement\s+status|Candidate\s+evidence|Suggested\s+followups|question_plan|candidate_evidence|verification_reason|stage\/category\/intent|lead_role|support_roles|assessment_points|selected_questions|used_slice_ids|routed[_\s-]*slice|routed\s+slices|evaluation_focus|selected_followups|chain[-\s]?of[-\s]?thought|Use\s+the\s+self[-\s]?introduction|Deep[-\s]?dive\s+the\s+most\s+important\s+project|Validate\s+mastery\s+of\s+core\s+knowledge|Evaluate\s+collaboration|Use\s+debugging\s+or\s+optimization|Further\s+verify\s+role\s+boundaries|Use\s+business\s+changes|Close\s+the\s+interview|Probe\s+technical\s+depth|题目计划|评估重点|主持人推理|内部面板|内部字段|候选人证据|蓝图优先级|链式思考|\b(stage|category|intent|moderator|schema|step|type|goal|priority|focus|blueprint)\b\s*[:=]/i.test(value)
}

export function renderContent(text) {
  if (!text) return ''
  if (hasInternalPromptLeak(text)) {
    return '题目生成异常：系统已拦截内部调试信息，请刷新页面或重新开始面试。'
  }
  return String(text)
    .replace(/```json\s*\{[\s\S]*?\}\s*```/g, '')
    .replace(/\{[^{}]*"score"\s*:\s*[\d.]+[^{}]*\}/g, '')
    .trim()
}

export function safeText(text) {
  return renderContent(text)
}

export function formatStreamError(error) {
  const message = error?.message || String(error || '')
  if (/Expecting .*delimiter|JSONDecodeError|json parser|JSON\.parse|unterminated string/i.test(message)) {
    return '本轮评分生成异常，请重试或刷新查看记录。'
  }
  return message || '回答提交失败'
}

export function safeJoin(items, separator = '；') {
  if (!Array.isArray(items)) return ''
  return items.map((item) => safeText(item)).filter(Boolean).join(separator)
}

export function withTimeout(promise, timeoutMs, message) {
  let timeoutId
  const timeoutPromise = new Promise((_, reject) => {
    timeoutId = setTimeout(() => reject(new Error(message)), timeoutMs)
  })
  return Promise.race([promise, timeoutPromise]).finally(() => clearTimeout(timeoutId))
}
