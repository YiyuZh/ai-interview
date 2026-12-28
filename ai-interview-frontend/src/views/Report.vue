<template>
  <div class="container">
    <div v-if="loading" class="loading">加载报告中...</div>

    <div v-else-if="report" class="report-wrapper">
      <div class="card score-card">
        <div class="score-circle">
          <span class="score-num">{{ data.overall_score }}</span>
          <span class="score-label">/10</span>
        </div>
        <div class="score-info">
          <h2>岗位面试评估报告</h2>
          <p v-if="report.hire_recommendation" class="hire-rec">{{ report.hire_recommendation }}</p>
        </div>
      </div>

      <CaseDataContributionCard
        :consented="caseDataContributionConsent"
        :saving="caseConsentSaving"
        :message="caseConsentMessage"
        @set-consent="setCaseDataContributionConsent"
      />

      <div v-if="report.summary" class="card section-card">
        <h3>总体评价</h3>
        <p class="section-text">{{ report.summary }}</p>
      </div>

      <div class="card section-card difficulty-report-card">
        <h3>本场难度标尺</h3>
        <div class="difficulty-report-grid">
          <strong>{{ difficultyProfile.public_label }} · {{ difficultyProfile.company_archetype }}</strong>
          <span>{{ difficultyProfile.question_strategy_summary }}</span>
          <em>评分标尺：{{ difficultyProfile.rubric_summary }}</em>
        </div>
      </div>

      <div v-if="data.interview_mode === 'panel'" class="card panel-note-card section-card">
        <h3>多角色协同评估模式</h3>
        <p class="panel-note-text">
          本场测评启用了“内部多角色协同 + 单主持人对外输出”模式。你看到的提问与反馈，来自岗位画像、简历证据和表达逻辑等多个视角的综合判断。
        </p>
        <p v-if="report.mode_label" class="panel-mode-label">{{ report.mode_label }}</p>
      </div>

      <div v-if="hasMatchingMetrics" class="card section-card">
        <h3>岗位匹配指标</h3>
        <div class="metric-row">
          <span>关键词覆盖：{{ percentText(matchingMetrics.keyword_coverage?.score) }}</span>
          <span>语义分：{{ matchingMetrics.semantic_score ?? '-' }}</span>
          <span class="semantic-source">{{ semanticSourceLabel(matchingMetrics) }}</span>
          <span>规则分：{{ matchingMetrics.rule_score ?? '-' }}</span>
          <span>最终分：{{ matchingMetrics.final_score ?? '-' }}</span>
        </div>
      </div>

      <div v-if="abilityGapItems.length" class="card section-card">
        <h3>能力差距优先级</h3>
        <div class="ability-gap-list">
          <div v-for="item in abilityGapItems" :key="item.ability_id" class="ability-gap-item">
            <div class="ability-gap-head">
              <strong>{{ item.name }}</strong>
              <span>优先级 {{ item.priority_score }}</span>
              <span class="evidence-status" :class="evidenceStatusClass(item.evidence_status)">
                {{ evidenceStatusLabel(item.evidence_status) }}
              </span>
            </div>
            <p>当前 {{ item.current_level }} / 要求 {{ item.required_level }}，差距 {{ item.gap }}，匹配 {{ item.match_score }}%。</p>
            <p class="ability-gap-evidence">{{ item.evidence_basis }}</p>
            <p v-if="item.evidence_status === 'claimed_only' || item.evidence_status === 'indirect'" class="evidence-status-hint">
              {{ evidenceStatusHint(item.evidence_status) }}
            </p>
            <button class="task-add-btn" type="button" @click="addGapTask(item)">加入学习任务</button>
          </div>
        </div>
      </div>

      <div v-if="planAbilityOptions.length" class="card section-card plan-builder-card">
        <div class="plan-builder-head">
          <div>
            <h3>生成本轮学习计划</h3>
            <p>从报告里选择本轮最需要提升的能力，系统会基于目标岗位、报告短板和学习路线生成一个可编辑计划。</p>
          </div>
          <button class="btn-primary diagnosis-link task-link" type="button" :disabled="generatingPlan || !selectedPlanAbilityIds.length" @click="generatePlanFromReport">
            {{ generatingPlan ? '生成中...' : '生成本轮学习计划' }}
          </button>
        </div>
        <div class="plan-ability-list">
          <label v-for="item in planAbilityOptions" :key="item.ability_id" class="plan-ability-item">
            <input v-model="selectedPlanAbilityIds" type="checkbox" :value="item.ability_id" />
            <span>
              <strong>{{ item.ability_name }}</strong>
              <em>{{ item.evidence_basis || item.recommended_action || '来自本次报告' }}</em>
            </span>
          </label>
        </div>
        <p class="plan-builder-note">默认生成草稿计划，进入学习任务页后可以继续编辑任务、调整顺序和记录笔记。</p>
      </div>

      <div class="card section-card diagnosis-link-card">
        <div>
          <h3>能力提升计划</h3>
          <p>报告页只负责把短板加入任务库；学习笔记、完成状态、导入导出统一到学习任务页处理。</p>
          <p v-if="learningPlanTasks.length" class="task-hint">当前报告可加入 {{ learningPlanTasks.length }} 项系统生成任务。</p>
          <p v-if="taskMessage" class="task-message">{{ taskMessage }}</p>
        </div>
        <div class="diagnosis-actions">
          <button v-if="learningPlanTasks.length" class="btn-secondary diagnosis-link" type="button" @click="addLearningPlanTasks">
            加入全部学习任务
          </button>
          <router-link to="/learning-tasks" class="btn-primary diagnosis-link task-link">
            查看学习任务
          </router-link>
          <router-link :to="trainingReviewLink" class="btn-secondary diagnosis-link">
            进入训练复盘
          </router-link>
          <router-link :to="abilityDiagnosisLink" class="btn-secondary diagnosis-link">
            回到能力诊断
          </router-link>
        </div>
      </div>

      <div v-if="report.panel_summary?.length" class="card section-card">
        <h3>分视角结论</h3>
        <ul class="panel-list">
          <li v-for="(item, i) in report.panel_summary" :key="i">{{ formatInsightItem(item) }}</li>
        </ul>
      </div>

      <div v-if="report.training_priorities?.length" class="card section-card">
        <h3>后续求职训练建议</h3>
        <ul class="panel-list action-list">
          <li v-for="(item, i) in report.training_priorities" :key="i">
            <span>{{ formatInsightItem(item) }}</span>
            <button type="button" @click="addTextTask(item, 'report_training', i)">加入学习任务</button>
          </li>
        </ul>
      </div>

      <div v-if="report.common_gaps?.length" class="card section-card">
        <h3>高频短板</h3>
        <ul class="panel-list action-list">
          <li v-for="(item, i) in report.common_gaps" :key="i">
            <span>{{ formatInsightItem(item) }}</span>
            <button type="button" @click="addTextTask(item, 'report_weakness', i)">加入学习任务</button>
          </li>
        </ul>
      </div>

      <div v-if="report.common_strengths?.length" class="card section-card">
        <h3>高频补强证据</h3>
        <ul class="panel-list">
          <li v-for="(item, i) in report.common_strengths" :key="`strength-${i}`">{{ formatInsightItem(item) }}</li>
        </ul>
      </div>

      <div v-if="report.followup_loop_summary?.length" class="card section-card">
        <h3>追问闭环摘要</h3>
        <ul class="panel-list">
          <li v-for="(item, i) in report.followup_loop_summary" :key="`loop-${i}`">{{ formatInsightItem(item) }}</li>
        </ul>
      </div>

      <div v-if="report.claim_confidence_summary?.length" class="card section-card">
        <h3>高风险表述变化</h3>
        <ul class="panel-list">
          <li v-for="(item, i) in report.claim_confidence_summary" :key="`claim-${i}`">{{ formatInsightItem(item) }}</li>
        </ul>
      </div>

      <div v-if="report.evidence_summary?.length" class="card section-card">
        <h3>评估依据</h3>
        <ul class="panel-list">
          <li v-for="(item, i) in report.evidence_summary" :key="`evidence-${i}`">{{ formatInsightItem(item) }}</li>
        </ul>
        <p v-if="report.evidence_stats" class="panel-mode-label">
          已覆盖 {{ report.evidence_stats.questions_with_evidence || 0 }}/{{ report.evidence_stats.total_questions || data.total_questions || 0 }} 题，
          共命中 {{ report.evidence_stats.retrieved_slice_count || 0 }} 条关键切片。
        </p>
      </div>

      <div class="two-col section-card">
        <div v-if="report.strengths?.length" class="card">
          <h3 class="good-title">优势</h3>
          <ul class="basic-list">
            <li v-for="(s, i) in report.strengths" :key="i">{{ s }}</li>
          </ul>
        </div>
        <div v-if="report.weaknesses?.length" class="card">
          <h3 class="bad-title">不足</h3>
          <ul class="basic-list action-list">
            <li v-for="(w, i) in report.weaknesses" :key="i">
              <span>{{ w }}</span>
              <button type="button" @click="addTextTask(w, 'report_weakness', i)">加入学习任务</button>
            </li>
          </ul>
        </div>
      </div>

      <div v-if="report.suggestions?.length" class="card section-card">
        <h3>改进建议</h3>
        <ul class="basic-list">
          <li v-for="(s, i) in report.suggestions" :key="i">{{ s }}</li>
        </ul>
      </div>

      <div v-if="report.question_scores?.length" class="card section-card">
        <h3>各题得分与原子评分清单</h3>
        <div v-for="(q, i) in report.question_scores" :key="i" class="q-score-item">
          <div class="q-score-header">
            <span class="q-index">Q{{ i + 1 }}</span>
            <span class="q-text">{{ sanitizedQuestion(q.question) }}</span>
            <span v-if="q.redo_count > 0" class="q-redo-badge">已重练 {{ q.redo_count }} 次</span>
            <button type="button" class="q-redo-trigger" @click="openReportRedo(q, i)">
              {{ reportRedoIndex === i ? '收起重练' : '针对本题重练' }}
            </button>
            <span
              class="q-score"
              :style="{ color: q.score >= 7 ? '#059669' : q.score >= 5 ? '#d97706' : '#dc2626' }"
            >
              {{ q.score }}
            </span>
          </div>
          <div class="q-bar">
            <div
              class="q-bar-fill"
              :style="{ width: `${q.score * 10}%`, background: q.score >= 7 ? '#10b981' : q.score >= 5 ? '#f59e0b' : '#ef4444' }"
            ></div>
          </div>
          <p v-if="q.feedback" class="q-feedback-note">{{ q.feedback }}</p>
          <ul v-if="q.rubric_checklist?.length" class="q-rubric-list">
            <li v-for="(item, idx) in q.rubric_checklist" :key="`qr-${i}-${idx}`" :class="['q-rubric-item', `status-${item.status || 'partial'}`]">
              <span class="q-rubric-tag">{{ reportChecklistStatusLabel(item.status) }}</span>
              <span><strong>{{ item.criterion }}</strong><template v-if="item.evidence"> — {{ item.evidence }}</template></span>
            </li>
          </ul>
          <p v-if="q.actionable_tip" class="q-tip-note">改进建议：{{ q.actionable_tip }}</p>
          <div v-if="reportRedoDeltaByIndex[i]" class="q-redo-delta">
            重练结果：{{ reportRedoDeltaByIndex[i].previous_score }} -> {{ reportRedoDeltaByIndex[i].score }}
            （{{ reportRedoDeltaByIndex[i].score_delta >= 0 ? `+${reportRedoDeltaByIndex[i].score_delta}` : reportRedoDeltaByIndex[i].score_delta }}）
            <span v-if="reportRedoDeltaByIndex[i].newly_covered_points?.length">
              · 新补齐：{{ reportRedoDeltaByIndex[i].newly_covered_points.join('；') }}
            </span>
          </div>
          <div v-if="reportRedoIndex === i" class="q-redo-box">
            <textarea
              v-model="reportRedoText"
              rows="3"
              placeholder="针对上面标为“待补齐”的要点重新组织你的回答..."
              :disabled="reportRedoSubmitting"
            ></textarea>
            <p v-if="reportRedoError" class="q-redo-error">{{ reportRedoError }}</p>
            <div class="q-redo-actions">
              <button
                type="button"
                class="btn-primary"
                :disabled="!reportRedoText.trim() || reportRedoSubmitting"
                @click="submitReportRedo(q, i)"
              >
                {{ reportRedoSubmitting ? '深度模型重评中...' : '提交单题重练' }}
              </button>
              <button type="button" class="btn-secondary" :disabled="reportRedoSubmitting" @click="cancelReportRedo">取消</button>
            </div>
          </div>
        </div>
      </div>

      <div class="report-actions">
        <router-link
          to="/resume/upload"
          class="btn-primary"
          style="display:inline-block;padding:10px 24px;color:white;border-radius:8px;margin-right:12px"
        >
          再测一次
        </router-link>
        <router-link
          to="/dashboard"
          class="btn-secondary"
          style="display:inline-block;padding:10px 24px;border-radius:8px"
        >
          返回工作台
        </router-link>
      </div>
    </div>

    <div v-else class="card empty-card">
      <p>{{ reportError || '报告加载失败' }}</p>
      <AiConfigErrorNotice :error="reportError" />
      <router-link to="/dashboard" class="empty-link">返回工作台</router-link>
    </div>
  </div>
</template>

<script setup>
import { computed, onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import CaseDataContributionCard from '../components/CaseDataContributionCard.vue'
import AiConfigErrorNotice from '../components/AiConfigErrorNotice.vue'
import { getReport, redoQuestionAnswer, updateCaseDataContributionConsent } from '../api/interview'
import { generateLearningPlan } from '../api/learningPlans'
import {
  taskFromAbilityGap,
  taskFromLearningPlan,
  taskFromText,
  upsertLearningTaskToServer,
  upsertLearningTasksToServer
} from '../utils/learningTasks'
import { evidenceStatusClass, evidenceStatusHint, evidenceStatusLabel } from '../utils/evidenceStatus'
import { normalizeResumeEvaluation } from '../utils/resumeEvaluation'
import { getInterviewDifficultyProfile } from '../utils/interviewDifficulty'

const route = useRoute()
const router = useRouter()
const interviewId = route.params.id
const data = ref(null)
const report = ref(null)
const loading = ref(true)
const reportError = ref('')
const taskMessage = ref('')
const generatingPlan = ref(false)
const selectedPlanAbilityIds = ref([])
const caseDataContributionConsent = ref(false)
const caseConsentSaving = ref(false)
const caseConsentMessage = ref('')
const reportRedoIndex = ref(null)
const reportRedoText = ref('')
const reportRedoSubmitting = ref(false)
const reportRedoError = ref('')
const reportRedoDeltaByIndex = ref({})

function reportChecklistStatusLabel(status) {
  if (status === 'covered') return '已命中'
  if (status === 'missed') return '待补齐'
  return '部分命中'
}

function openReportRedo(q, idx) {
  if (reportRedoIndex.value === idx) {
    cancelReportRedo()
    return
  }
  reportRedoIndex.value = idx
  reportRedoText.value = q?.answer || ''
  reportRedoError.value = ''
}

function cancelReportRedo() {
  reportRedoIndex.value = null
  reportRedoText.value = ''
  reportRedoError.value = ''
}

async function submitReportRedo(q, idx) {
  const answerText = reportRedoText.value.trim()
  if (!answerText || reportRedoSubmitting.value) return
  const questionIndex = Number.isInteger(Number(q?.question_index)) ? Number(q.question_index) : idx
  reportRedoSubmitting.value = true
  reportRedoError.value = ''
  try {
    const res = await redoQuestionAnswer(interviewId, questionIndex, answerText)
    q.score = res.score
    q.answer = res.answer || answerText
    q.feedback = res.feedback || q.feedback
    q.rubric_checklist = res.rubric_checklist || q.rubric_checklist
    q.covered_points = res.covered_points || q.covered_points
    q.missed_points = res.missed_points || q.missed_points
    q.actionable_tip = res.actionable_tip || q.actionable_tip
    q.redo_count = res.redo_count || ((q.redo_count || 0) + 1)
    if (res.overall_score !== null && res.overall_score !== undefined && data.value) {
      data.value.overall_score = res.overall_score
    }
    reportRedoDeltaByIndex.value = {
      ...reportRedoDeltaByIndex.value,
      [idx]: res
    }
    reportRedoIndex.value = null
    reportRedoText.value = ''
  } catch (error) {
    reportRedoError.value = error?.message || '单题重练失败，请稍后重试。'
  } finally {
    reportRedoSubmitting.value = false
  }
}
const resumeEvaluation = computed(() => normalizeResumeEvaluation(report.value || {}))
const matchingMetrics = computed(() => resumeEvaluation.value.matchingMetrics || null)
const difficultyProfile = computed(() => getInterviewDifficultyProfile(
  data.value?.difficulty_profile?.level || data.value?.difficulty || 'medium',
  data.value?.difficulty_profile || null
))
const hasMatchingMetrics = computed(() => Boolean(
  report.value?.resume_evaluation_snapshot
  || report.value?.matching_metrics
  || report.value?.ability_gap_profile
))
const abilityGapItems = computed(() => {
  const profile = resumeEvaluation.value.abilityProfile
  const topGaps = profile?.top_gaps
  const items = Array.isArray(topGaps) && topGaps.length ? topGaps : profile?.items
  return Array.isArray(items) ? items.slice(0, 5) : []
})
const planAbilityOptions = computed(() => {
  const items = []
  abilityGapItems.value.forEach((item, index) => {
    items.push({
      ...item,
      ability_id: item.ability_id || `gap_${index + 1}`,
      ability_name: item.name || item.ability_name || `能力 ${index + 1}`,
      evidence_basis: item.evidence_basis || item.reason || '',
      action_type: item.action_type || 'learning_gap',
      evidence_status: item.evidence_status || 'missing'
    })
  })
  ;(report.value?.training_priorities || []).slice(0, 4).forEach((item, index) => {
    const text = formatInsightItem(item)
    if (text) {
      items.push({
        ability_id: `training_${index + 1}`,
        ability_name: text.length > 36 ? `${text.slice(0, 36)}...` : text,
        evidence_basis: text,
        action_type: 'learning_gap',
        evidence_status: 'missing',
        priority_score: 70
      })
    }
  })
  const seen = new Set()
  return items.filter((item) => {
    const key = item.ability_name || item.ability_id
    if (!key || seen.has(key)) return false
    seen.add(key)
    return true
  }).slice(0, 8)
})
const learningPlan = computed(() => resumeEvaluation.value.learningPlan || null)
const learningPlanTasks = computed(() => {
  const tasks = learningPlan.value?.tasks
  return Array.isArray(tasks) ? tasks : []
})
const learningPlanTarget = computed(() => learningPlan.value?.target_position || data.value?.target_position || '')
const abilityDiagnosisLink = computed(() => ({
  path: '/ability-diagnosis',
  query: data.value?.resume_id ? { resume_id: data.value.resume_id } : {}
}))
const trainingReviewLink = computed(() => ({
  path: '/training-review',
  query: { interview_id: interviewId }
}))

const taskContext = computed(() => ({
  target_position: learningPlanTarget.value || data.value?.target_position || '',
  resume_id: data.value?.resume_id || '',
  interview_id: interviewId,
  source_id: interviewId
}))

function formatInsightItem(item) {
  if (!item) return ''
  if (typeof item === 'string') return item
  if (typeof item === 'object') {
    if (item.title && item.summary) return `${item.title}：${item.summary}`
    return item.summary || item.title || item.focus || item.priority || JSON.stringify(item)
  }
  return String(item)
}

function percentText(value) {
  if (typeof value !== 'number') return '-'
  return `${Math.round(value * 100)}%`
}

function semanticSourceLabel(metrics) {
  if (!metrics) return 'TF-IDF 回退'
  if (metrics.semantic_backend === 'deepseek_embedding') return 'DeepSeek embedding'
  if (metrics.semantic_backend === 'openai_embedding') return 'OpenAI embedding'
  if (String(metrics.embedding_status || '').startsWith('fallback')) return 'TF-IDF 回退'
  return 'TF-IDF'
}

function sanitizedQuestion(text) {
  const value = String(text || '').trim()
  if (!value) return '题目已被安全隐藏'
  const leakPattern = /Blueprint priority|Assess boundary|Place the candidate|Question plan|evaluation_focus|selected_followups|moderator|schema|chain-of-thought|stage\/category\/intent|question_plan|blueprint|lead_role|support_roles|题目计划|评估重点|主持人推理|内部面板|内部字段|候选人证据|蓝图优先级|链式思考/i
  if (leakPattern.test(value)) {
    return '题目文本包含内部生成信息，已在报告页隐藏；请以面试记录中的安全题目为准。'
  }
  return value
}

function setTaskMessage(text) {
  taskMessage.value = text
}

async function addGapTask(item) {
  try {
    await upsertLearningTaskToServer(taskFromAbilityGap(item, {
      ...taskContext.value,
      source_type: 'ability_gap',
      source_id: `${interviewId}_${item.ability_id || item.name || 'gap'}`
    }))
    setTaskMessage('已加入账号学习任务。')
  } catch (e) {
    setTaskMessage(e.message || '加入学习任务失败，请确认登录状态和服务器连接。')
  }
}

async function addLearningPlanTasks() {
  const tasks = learningPlanTasks.value.map((task, index) => taskFromLearningPlan(task, {
    ...taskContext.value,
    source_type: 'learning_plan',
    source_id: `${interviewId}_plan_${task.task_id || task.ability_id || index}`
  }))
  try {
    await upsertLearningTasksToServer(tasks)
    setTaskMessage(`已加入 ${tasks.length} 项账号学习任务。`)
  } catch (e) {
    setTaskMessage(e.message || '批量加入学习任务失败，请确认登录状态和服务器连接。')
  }
}

async function addTextTask(item, sourceType, index) {
  const text = formatInsightItem(item)
  try {
    await upsertLearningTaskToServer(taskFromText(text, {
      ...taskContext.value,
      source_type: sourceType,
      source_id: `${interviewId}_${sourceType}_${index}`,
      ability_name: sourceType === 'report_weakness' ? '报告短板' : '训练建议'
    }))
    setTaskMessage('已加入账号学习任务。')
  } catch (e) {
    setTaskMessage(e.message || '加入学习任务失败，请确认登录状态和服务器连接。')
  }
}

async function generatePlanFromReport() {
  const selected = planAbilityOptions.value.filter(item => selectedPlanAbilityIds.value.includes(item.ability_id))
  if (!selected.length) {
    setTaskMessage('请先选择至少一个本轮要提升的能力。')
    return
  }
  generatingPlan.value = true
  try {
    const plan = await generateLearningPlan({
      target_position: learningPlanTarget.value || data.value?.target_position || '',
      resume_id: data.value?.resume_id || undefined,
      interview_id: Number(interviewId),
      selected_abilities: selected,
      abilities: selected,
      plan_days: 14,
      daily_minutes: 45,
      persist: true,
      allow_web_search: false
    })
    const planId = plan.learning_plan_id || plan.id
    setTaskMessage('学习计划草稿已生成。')
    if (planId) {
      router.push({ path: '/learning-tasks', query: { plan_id: planId } })
    }
  } catch (e) {
    setTaskMessage(e.message || '学习计划生成失败，请稍后重试。')
  } finally {
    generatingPlan.value = false
  }
}

async function setCaseDataContributionConsent(consent) {
  caseConsentSaving.value = true
  caseConsentMessage.value = ''
  try {
    const result = await updateCaseDataContributionConsent(interviewId, consent)
    caseDataContributionConsent.value = Boolean(result.data_contribution_consent)
    data.value = {
      ...(data.value || {}),
      data_contribution_consent: caseDataContributionConsent.value,
      privacy_consent_snapshot: result.privacy_consent_snapshot
    }
    caseConsentMessage.value = consent
      ? '已记录本次案例授权，可进入后台人工评分和去标识化评测数据沉淀。'
      : '已撤回本次案例的数据贡献授权，后续导出和人工评分沉淀会跳过该案例。'
  } catch (e) {
    caseConsentMessage.value = e.message || '更新本次案例授权失败，请稍后重试。'
  } finally {
    caseConsentSaving.value = false
  }
}

onMounted(async () => {
  try {
    const res = await getReport(interviewId)
    data.value = res
    report.value = res.report || {}
    caseDataContributionConsent.value = Boolean(res.data_contribution_consent)
  } catch (e) {
    console.error(e)
    reportError.value = e.message || '报告加载失败'
  } finally {
    loading.value = false
  }
})
</script>

<style scoped>
.loading {
  text-align: center;
  padding: 80px;
  color: #6b7280;
}

.report-wrapper {
  max-width: 700px;
  margin: 30px auto;
}

.section-card {
  margin-top: 16px;
}

.difficulty-report-grid {
  display: grid;
  gap: 6px;
}

.difficulty-report-grid strong {
  color: #111827;
}

.difficulty-report-grid span,
.difficulty-report-grid em {
  color: #475569;
  font-size: 14px;
  line-height: 1.6;
  font-style: normal;
}

.diagnosis-link-card {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
}

.diagnosis-link-card p {
  margin-top: 4px;
  color: #6b7280;
  font-size: 14px;
  line-height: 1.7;
}

.diagnosis-link {
  flex-shrink: 0;
  display: inline-block;
  padding: 9px 14px;
  border-radius: 8px;
}

.diagnosis-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  justify-content: flex-end;
}

.task-link {
  color: white;
}

.task-hint,
.task-message {
  margin-top: 6px;
  font-size: 13px;
}

.task-message {
  color: #047857;
}

.plan-builder-card {
  display: grid;
  gap: 14px;
  border-left: 4px solid #0f766e;
}

.plan-builder-head {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  gap: 16px;
}

.plan-builder-head p,
.plan-builder-note {
  margin-top: 4px;
  color: #6b7280;
  font-size: 13px;
  line-height: 1.7;
}

.plan-ability-list {
  display: grid;
  gap: 8px;
}

.plan-ability-item {
  display: flex;
  gap: 10px;
  padding: 10px 12px;
  border: 1px solid #e5e7eb;
  border-radius: 8px;
  background: #f9fafb;
}

.plan-ability-item input {
  width: auto;
  margin-top: 3px;
}

.plan-ability-item span {
  display: grid;
  gap: 4px;
}

.plan-ability-item strong {
  color: #111827;
}

.plan-ability-item em {
  color: #6b7280;
  font-size: 12px;
  font-style: normal;
  line-height: 1.6;
}

.ability-gap-list {
  display: grid;
  gap: 10px;
}

.ability-gap-item {
  padding: 12px;
  border: 1px solid #e5e7eb;
  border-radius: 8px;
  background: #f9fafb;
}

.ability-gap-head {
  display: flex;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: 6px;
}

.ability-gap-head strong {
  color: #111827;
}

.ability-gap-head span {
  color: #1d4ed8;
  font-size: 12px;
  white-space: nowrap;
}

.evidence-status {
  padding: 4px 9px;
  border-radius: 999px;
  font-size: 11px !important;
  font-weight: 600;
}

.evidence-status-direct { color: #065f46 !important; background: #d1fae5; }
.evidence-status-indirect { color: #1d4ed8 !important; background: #dbeafe; }
.evidence-status-claimed_only,
.evidence-status-needs_verification { color: #92400e !important; background: #fef3c7; }
.evidence-status-missing { color: #991b1b !important; background: #fee2e2; }

.evidence-status-hint {
  color: #92400e !important;
  background: #fffbeb;
  border-left: 3px solid #f59e0b;
  padding: 6px 8px;
  border-radius: 6px;
}

.ability-gap-item p {
  color: #6b7280;
  font-size: 13px;
  line-height: 1.7;
}

.ability-gap-evidence {
  margin-top: 4px;
}

.task-add-btn,
.action-list button {
  margin-top: 8px;
  padding: 6px 10px;
  border-radius: 6px;
  background: #e5e7eb;
  color: #374151;
  font-size: 12px;
}

.task-add-btn:hover,
.action-list button:hover {
  background: #d1d5db;
}

.score-card {
  display: flex;
  align-items: center;
  gap: 24px;
}

.score-circle {
  width: 90px;
  height: 90px;
  border-radius: 50%;
  background: linear-gradient(135deg, #4f46e5, #7c3aed);
  display: flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
}

.score-num {
  font-size: 32px;
  font-weight: 700;
  color: white;
}

.score-label {
  font-size: 14px;
  color: rgba(255, 255, 255, 0.7);
}

.score-info h2 {
  font-size: 20px;
  margin-bottom: 4px;
}

.hire-rec {
  font-size: 14px;
  color: #6b7280;
  margin-top: 4px;
}

.metric-row {
  display: grid;
  grid-template-columns: repeat(5, minmax(0, 1fr));
  gap: 10px;
}

.metric-row span {
  padding: 10px 12px;
  border-radius: 8px;
  background: #f9fafb;
  color: #374151;
  font-size: 13px;
}

.metric-row .semantic-source {
  background: #eef2ff;
  color: #4338ca;
}

.section-text {
  font-size: 14px;
  line-height: 1.8;
  color: #374151;
}

.panel-note-card {
  background: linear-gradient(135deg, rgba(79, 70, 229, 0.08), rgba(16, 185, 129, 0.08));
  border: 1px solid rgba(79, 70, 229, 0.12);
}

.panel-note-text {
  font-size: 14px;
  line-height: 1.8;
  color: #374151;
}

.panel-mode-label {
  margin-top: 10px;
  font-size: 12px;
  color: #4338ca;
}

.panel-list,
.basic-list {
  list-style: none;
  padding: 0;
}

.panel-list li,
.basic-list li {
  position: relative;
  padding-left: 16px;
  font-size: 14px;
  line-height: 1.8;
}

.action-list li {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 10px;
}

.action-list li span {
  flex: 1;
}

.panel-list li::before,
.basic-list li::before {
  content: '•';
  position: absolute;
  left: 0;
  color: #6b7280;
}

.two-col {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 16px;
}

.good-title {
  margin-bottom: 10px;
  color: #059669;
}

.bad-title {
  margin-bottom: 10px;
  color: #dc2626;
}

.q-score-item {
  margin-bottom: 14px;
}

.q-score-header {
  display: flex;
  align-items: center;
  gap: 10px;
  margin-bottom: 6px;
  font-size: 14px;
}

.q-index {
  background: #f3f4f6;
  padding: 2px 8px;
  border-radius: 4px;
  font-weight: 600;
  font-size: 12px;
  color: #6b7280;
}

.q-text {
  flex: 1;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.q-score {
  font-weight: 700;
  font-size: 16px;
}

.q-bar {
  height: 6px;
  background: #f3f4f6;
  border-radius: 3px;
  overflow: hidden;
}

.q-bar-fill {
  height: 100%;
  border-radius: 3px;
  transition: width 0.5s ease;
}

.report-actions {
  text-align: center;
  margin-top: 24px;
  margin-bottom: 40px;
}

.empty-card {
  text-align: center;
  padding: 60px;
  max-width: 500px;
  margin: 60px auto;
}

.empty-link {
  margin-top: 12px;
  display: inline-block;
}

@media (max-width: 768px) {
  .score-card {
    flex-direction: column;
    align-items: flex-start;
  }

  .diagnosis-link-card {
    flex-direction: column;
    align-items: stretch;
  }

  .plan-builder-head {
    flex-direction: column;
  }

  .two-col {
    grid-template-columns: 1fr;
  }

  .metric-row {
    grid-template-columns: 1fr 1fr;
  }

  .q-score-header {
    align-items: flex-start;
    flex-wrap: wrap;
  }

  .q-text {
    white-space: normal;
  }
}

.q-redo-badge {
  font-size: 11px;
  padding: 2px 8px;
  border-radius: 999px;
  background: #ecfdf5;
  color: #047857;
}

.q-redo-trigger {
  padding: 3px 10px;
  font-size: 12px;
  border-radius: 6px;
  border: 1px solid #c7d2fe;
  background: #eef2ff;
  color: #3730a3;
  cursor: pointer;
}

.q-feedback-note {
  margin: 8px 0 6px;
  font-size: 13px;
  color: #4b5563;
  line-height: 1.6;
}

.q-rubric-list {
  list-style: none;
  margin: 6px 0;
  padding: 0;
  display: grid;
  gap: 5px;
}

.q-rubric-item {
  display: flex;
  align-items: flex-start;
  gap: 8px;
  font-size: 12px;
  line-height: 1.5;
  color: #374151;
}

.q-rubric-tag {
  flex-shrink: 0;
  padding: 1px 6px;
  border-radius: 4px;
  font-size: 11px;
  font-weight: 600;
}

.q-rubric-item.status-covered .q-rubric-tag {
  background: #ecfdf5;
  color: #047857;
}

.q-rubric-item.status-partial .q-rubric-tag {
  background: #fffbeb;
  color: #b45309;
}

.q-rubric-item.status-missed .q-rubric-tag {
  background: #fef2f2;
  color: #b91c1c;
}

.q-tip-note {
  margin: 6px 0 0;
  font-size: 12px;
  color: #3730a3;
}

.q-redo-delta {
  margin-top: 8px;
  padding: 8px 10px;
  border-radius: 8px;
  background: #ecfdf5;
  border: 1px solid #a7f3d0;
  color: #065f46;
  font-size: 12px;
}

.q-redo-box {
  margin-top: 10px;
  display: grid;
  gap: 8px;
}

.q-redo-box textarea {
  width: 100%;
  border: 1px solid #cbd5e1;
  border-radius: 8px;
  padding: 8px 10px;
  font-size: 13px;
}

.q-redo-error {
  margin: 0;
  font-size: 12px;
  color: #dc2626;
}

.q-redo-actions {
  display: flex;
  gap: 8px;
}
</style>
