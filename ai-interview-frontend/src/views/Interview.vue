<template>
  <div class="interview-page">
    <div v-if="preparing" class="prepare-overlay">
      <div class="prepare-card">
        <div class="ai-face-large">
          <svg viewBox="0 0 80 80" width="80" height="80">
            <circle cx="40" cy="40" r="38" fill="white" stroke="#4f46e5" stroke-width="2" />
            <ellipse cx="28" cy="36" rx="5" ry="6" fill="#1e1e1e">
              <animate attributeName="ry" values="6;1;6" dur="2.5s" repeatCount="indefinite" />
            </ellipse>
            <ellipse cx="52" cy="36" rx="5" ry="6" fill="#1e1e1e">
              <animate attributeName="ry" values="6;1;6" dur="2.5s" repeatCount="indefinite" />
            </ellipse>
            <path d="M30 52 Q40 60 50 52" stroke="#1e1e1e" stroke-width="2" fill="none" stroke-linecap="round" />
          </svg>
        </div>
        <h2 class="prepare-title">模拟面试即将开始</h2>
        <p class="prepare-tip">{{ prepareTip }}</p>
        <div class="prepare-progress">
          <div class="prepare-bar" :style="{ width: `${preparePercent}%` }"></div>
        </div>
        <p class="prepare-subtitle">AI 正在结合简历证据和岗位画像准备题目...</p>
      </div>
    </div>

    <div v-if="!preparing" class="interview-header">
      <div class="header-brand">
        <svg viewBox="0 0 32 32" width="24" height="24">
          <circle cx="16" cy="16" r="15" fill="white" stroke="#4f46e5" stroke-width="1.5" />
          <ellipse cx="11" cy="14" rx="2.5" ry="3" fill="#1e1e1e" />
          <ellipse cx="21" cy="14" rx="2.5" ry="3" fill="#1e1e1e" />
        </svg>
        <span>职启智评面试官</span>
      </div>
      <span class="progress">第 {{ currentIndex + 1 }} / {{ totalQuestions }} 题</span>
      <router-link
        to="/dashboard"
        class="btn-secondary"
        style="padding:4px 12px;font-size:12px;border-radius:6px;display:inline-block"
      >
        退出
      </router-link>
    </div>

    <div v-if="!preparing && loadError" class="interview-load-error card">
      <h2>面试记录暂时无法打开</h2>
      <p>{{ safeText(loadError) }}</p>
      <div class="load-error-actions">
        <button type="button" class="btn-secondary" @click="reloadMessages">重试</button>
        <router-link to="/dashboard" class="btn-secondary">返回工作台</router-link>
        <router-link v-if="loadErrorIsAiConfig" to="/profile" class="btn-primary">检查 AI 调用设置</router-link>
      </div>
    </div>

    <div v-if="!preparing && !loadError" class="interview-workspace">
      <aside class="interview-left-panel" aria-label="面试状态">
      <button type="button" class="mobile-focus-toggle btn-secondary" :aria-expanded="mobileFocusOpen" aria-controls="interview-focus-details" @click="mobileFocusOpen = !mobileFocusOpen">{{ mobileFocusOpen ? '收起训练重点' : '查看训练重点' }}</button>
      <div id="interview-focus-details" :class="{ 'mobile-collapsed': !mobileFocusOpen }">
    <div v-if="hasBlueprintCard" class="blueprint-card">
      <div class="blueprint-card-top">
        <div>
          <strong>当前训练重点</strong>
          <p class="blueprint-card-note">首轮提问和后续追问会优先围绕这些缺口与高风险点展开。</p>
        </div>
        <span class="blueprint-mode-chip">{{ interviewModeLabel }}</span>
      </div>
      <ul v-if="trainingFocus.length" class="blueprint-list">
        <li v-for="item in trainingFocus" :key="`focus-${item}`">{{ safeText(item) }}</li>
      </ul>
      <div v-if="highRiskClaims.length" class="blueprint-risk-block">
        <p class="blueprint-subtitle">当前高风险点</p>
        <ul class="blueprint-list compact">
          <li v-for="item in highRiskClaims" :key="`risk-${item}`">{{ safeText(item) }}</li>
        </ul>
      </div>
      <p v-if="blueprintEvidenceSummary.length" class="blueprint-evidence">
        证据摘要：{{ safeJoin(blueprintEvidenceSummary) }}
      </p>
    </div>

    <div class="difficulty-status-card">
      <strong>{{ difficultyProfile.public_label }} · {{ difficultyProfile.company_archetype }}</strong>
      <span>{{ difficultyProfile.question_strategy_summary }}</span>
      <em>评分标尺：{{ difficultyProfile.rubric_summary }}</em>
    </div>

    <div v-if="isPanelMode" class="panel-status-card">
      <div class="panel-status-top">
        <div>
          <strong>当前模式：多角色协同评估</strong>
          <p class="panel-status-note">
            对外仍然是单主持人提问；内部会综合岗位画像、简历证据、表达逻辑和改进潜力做选题、追问和评估。
          </p>
        </div>
        <span class="panel-status-chip">内部协同中</span>
      </div>
      <div class="panel-role-tags">
        <span v-for="item in panelRoleHints" :key="item" class="panel-role-tag">{{ item }}</span>
      </div>
      <p v-if="panelFallbackNotice" class="panel-fallback-note">
        {{ panelFallbackNotice }}
      </p>
      <details v-if="latestRoundSummary" class="round-summary">
        <summary>最近一轮内部评估</summary>
        <p v-if="latestRoundSummary.feedback" class="round-summary-feedback">
          {{ safeText(latestRoundSummary.feedback) }}
        </p>
        <ul v-if="latestRoundSummary.points.length" class="round-summary-list">
          <li v-for="(item, index) in latestRoundSummary.points" :key="`${item}-${index}`">{{ safeText(item) }}</li>
        </ul>
      </details>
    </div>

      </div>
      </aside>

      <section class="interview-center-panel" aria-label="面试交流">
    <div ref="chatArea" class="chat-area">
      <div v-for="(msg, i) in messages" :key="i" :class="['message', msg.role]">
        <div v-if="msg.role === 'interviewer'" class="avatar-col">
          <svg viewBox="0 0 40 40" width="36" height="36" class="ai-avatar">
            <circle cx="20" cy="20" r="19" fill="white" stroke="#e5e7eb" stroke-width="1" />
            <ellipse cx="14" cy="17" rx="2.5" ry="3" fill="#1e1e1e" />
            <ellipse cx="26" cy="17" rx="2.5" ry="3" fill="#1e1e1e" />
          </svg>
        </div>

        <div class="bubble">
          <div class="bubble-content" v-text="renderContent(msg.content)"></div>
          <div v-if="msg.score" class="bubble-score">评分 {{ msg.score }}/10</div>
        </div>

        <div v-if="msg.role === 'candidate'" class="avatar-col">
          <img
            v-if="userAvatar && !avatarError"
            :src="userAvatar"
            class="user-avatar"
            alt="me"
            @error="avatarError = true"
          />
          <div v-else class="user-avatar-placeholder">{{ userInitial }}</div>
        </div>
      </div>

      <div v-if="streamingText" class="message interviewer">
        <div class="avatar-col">
          <svg viewBox="0 0 40 40" width="36" height="36" class="ai-avatar thinking">
            <circle cx="20" cy="20" r="19" fill="white" stroke="#4f46e5" stroke-width="1.5" />
            <ellipse cx="14" cy="17" rx="2.5" ry="3" fill="#1e1e1e">
              <animate attributeName="ry" values="3;1;3" dur="1.5s" repeatCount="indefinite" />
            </ellipse>
            <ellipse cx="26" cy="17" rx="2.5" ry="3" fill="#1e1e1e">
              <animate attributeName="ry" values="3;1;3" dur="1.5s" repeatCount="indefinite" />
            </ellipse>
          </svg>
        </div>
        <div class="bubble">
          <div class="bubble-content streaming-content" v-text="renderContent(streamingText)"></div>
          <span class="cursor-blink">▌</span>
        </div>
      </div>

      <div v-if="thinking && !streamingText" class="message interviewer">
        <div class="avatar-col">
          <svg viewBox="0 0 40 40" width="36" height="36" class="ai-avatar thinking">
            <circle cx="20" cy="20" r="19" fill="white" stroke="#4f46e5" stroke-width="1.5" />
            <ellipse cx="14" cy="17" rx="2.5" ry="3" fill="#1e1e1e">
              <animate attributeName="ry" values="3;1;3" dur="1s" repeatCount="indefinite" />
            </ellipse>
            <ellipse cx="26" cy="17" rx="2.5" ry="3" fill="#1e1e1e">
              <animate attributeName="ry" values="3;1;3" dur="1s" repeatCount="indefinite" />
            </ellipse>
          </svg>
        </div>
        <div class="bubble thinking-bubble">
          <div class="thinking-header">
            <span class="dot-animation">深度评估中<span class="dots"></span></span>
            <span class="thinking-meta">{{ thinkingModelLabel }} · 已等待 {{ thinkingElapsed }}s</span>
          </div>
          <div class="thinking-steps" aria-label="评估阶段进度">
            <span :class="['thinking-step', { active: thinkingStageIndex >= 1, done: thinkingStageIndex > 1 }]">1. 整理回答</span>
            <span :class="['thinking-step', { active: thinkingStageIndex >= 2, done: thinkingStageIndex > 2 }]">2. 核验原子清单</span>
            <span :class="['thinking-step', { active: thinkingStageIndex >= 3 }]">3. 生成追问与建议</span>
          </div>
          <small v-if="streamStatus" class="stream-status-text">{{ safeText(streamStatus) }}</small>
        </div>
      </div>
    </div>

    <div
      v-if="!preparing && !loadError && latestRoundSummary && !roundSummaryDismissed"
      class="round-feedback-panel"
    >
      <div class="round-feedback-bar">
        <div class="round-feedback-main">
          <strong>上一题评分 {{ roundSummaryScoreText }}</strong>
          <span>按{{ difficultyProfile.public_label }}档位：{{ safeText(latestRoundSummary.questionTargetGap || latestRoundSummary.feedback || '本轮评估已完成，可以继续回答下一题。') }}</span>
        </div>
        <div class="round-feedback-actions">
          <span
            class="score-quality-badge"
            :class="`quality-${latestRoundSummary.evaluationQuality || 'unknown'}`"
          >
            {{ evaluationQualityLabel(latestRoundSummary.evaluationQuality) }}
          </span>
          <button
            v-if="canRetryRound(latestRoundSummary)"
            class="score-retry-btn"
            type="button"
            :disabled="!!reevaluatingScoreIds[latestRoundSummary.id]"
            @click="handleReevaluateScore(latestRoundSummary)"
          >
            {{ reevaluatingScoreIds[latestRoundSummary.id] ? '重评中...' : '重试评分' }}
          </button>
          <button
            v-if="latestRoundSummary && Number.isInteger(Number(latestRoundSummary.questionIndex))"
            class="score-redo-btn"
            type="button"
            @click="openRedoDrawer(latestRoundSummary)"
          >
            {{ latestRoundSummary.redoCount > 0 ? `再次重练 (已练 ${latestRoundSummary.redoCount} 次)` : '针对本题重练' }}
          </button>
          <button
            class="round-feedback-btn"
            type="button"
            :aria-expanded="roundSummaryExpanded"
            @click="roundSummaryExpanded = !roundSummaryExpanded"
          >
            {{ roundSummaryExpanded ? '收起详情' : '查看详情' }}
          </button>
          <button class="round-feedback-close" type="button" aria-label="关闭本轮评分反馈" @click="roundSummaryDismissed = true">
            ×
          </button>
        </div>
      </div>
      <div v-if="roundSummaryExpanded" class="round-feedback-detail">
        <div
          v-if="latestRoundSummary.rubricChecklist?.length || latestRoundSummary.actionableTip"
          class="rubric-checklist-box"
        >
          <div class="rubric-checklist-head">
            <strong>原子评分清单</strong>
            <span v-if="latestRoundSummary.previousScore !== null && latestRoundSummary.scoreDelta !== null" class="redo-delta-pill">
              重练对比：{{ formatScoreText(latestRoundSummary.previousScore) }} -> {{ formatScoreText(latestRoundSummary.score) }}（{{ formatScoreDelta(latestRoundSummary.scoreDelta) }}）
            </span>
          </div>
          <ul v-if="latestRoundSummary.rubricChecklist?.length" class="rubric-checklist-list">
            <li
              v-for="(item, idx) in latestRoundSummary.rubricChecklist"
              :key="`rubric-${idx}`"
              :class="['rubric-item', `status-${item.status || 'partial'}`]"
            >
              <span class="rubric-status-tag">{{ checklistStatusLabel(item.status) }}</span>
              <div class="rubric-item-body">
                <strong>{{ safeText(item.criterion) }}</strong>
                <span v-if="item.evidence">{{ safeText(item.evidence) }}</span>
              </div>
            </li>
          </ul>
          <p v-if="latestRoundSummary.actionableTip" class="rubric-tip">
            <strong>可执行改进：</strong>{{ safeText(latestRoundSummary.actionableTip) }}
          </p>
        </div>
        <p v-if="latestRoundSummary.questionReason" class="round-loop-feedback">
          {{ safeText(latestRoundSummary.questionReason) }}
        </p>
        <div class="round-loop-grid">
          <div v-if="latestRoundSummary.questionTargetGap" class="round-loop-block">
            <p class="round-loop-title">当前验证缺口</p>
            <p class="round-loop-text">{{ safeText(latestRoundSummary.questionTargetGap) }}</p>
          </div>
          <div v-if="latestRoundSummary.questionTargetEvidence.length" class="round-loop-block">
            <p class="round-loop-title">当前证据目标</p>
            <ul class="round-loop-list">
              <li
                v-for="(item, index) in latestRoundSummary.questionTargetEvidence"
                :key="`question-target-${item}-${index}`"
              >
                {{ safeText(item) }}
              </li>
            </ul>
          </div>
          <div v-if="latestRoundSummary.unresolvedGaps.length" class="round-loop-block">
            <p class="round-loop-title">仍待澄清</p>
            <ul class="round-loop-list">
              <li v-for="(item, index) in latestRoundSummary.unresolvedGaps" :key="`gap-${item}-${index}`">
                {{ safeText(item) }}
              </li>
            </ul>
          </div>
          <div v-if="latestRoundSummary.evidenceStrengthDelta.length" class="round-loop-block">
            <p class="round-loop-title">证据强度变化</p>
            <ul class="round-loop-list">
              <li
                v-for="(item, index) in latestRoundSummary.evidenceStrengthDelta"
                :key="`delta-${index}`"
              >
                {{ safeText(item.evidence) }}：{{ formatDeltaLabel(item.delta) }}
                <span v-if="item.reason" class="round-loop-inline-note">（{{ safeText(item.reason) }}）</span>
              </li>
            </ul>
          </div>
          <div v-if="latestRoundSummary.claimConfidenceChange.length" class="round-loop-block">
            <p class="round-loop-title">高风险表述置信度</p>
            <ul class="round-loop-list">
              <li
                v-for="(item, index) in latestRoundSummary.claimConfidenceChange"
                :key="`claim-${index}`"
              >
                {{ safeText(item.claim) }}：{{ formatConfidenceLevel(item.from_level) }} -> {{ formatConfidenceLevel(item.to_level) }}
              </li>
            </ul>
          </div>
          <div v-if="latestRoundSummary.nextBestFollowup" class="round-loop-block">
            <p class="round-loop-title">下一步最佳追问</p>
            <p class="round-loop-text">{{ safeText(latestRoundSummary.nextBestFollowup.question) }}</p>
            <p v-if="latestRoundSummary.nextBestFollowup.reason" class="round-loop-inline-note">
              {{ safeText(latestRoundSummary.nextBestFollowup.reason) }}
            </p>
            <p
              v-if="latestRoundSummary.nextBestFollowup.evidenceSourceSummary?.length"
              class="round-loop-inline-note"
            >
              证据来源：{{ safeJoin(latestRoundSummary.nextBestFollowup.evidenceSourceSummary) }}
            </p>
          </div>
        </div>
        <ul v-if="latestRoundSummary.points.length" class="round-summary-list compact">
          <li v-for="(item, index) in latestRoundSummary.points" :key="`round-point-${index}`">{{ safeText(item) }}</li>
        </ul>
      </div>
    </div>

    <div v-if="!preparing && !loadError && redoOpenItem" class="redo-drawer">
      <div class="redo-drawer-head">
        <div>
          <strong>单题重练 · {{ redoOpenItem.label }}</strong>
          <p v-if="redoOpenItem.questionText" class="redo-drawer-question">{{ safeText(redoOpenItem.questionText) }}</p>
        </div>
        <button type="button" class="round-feedback-close" aria-label="关闭单题重练" @click="closeRedoDrawer">×</button>
      </div>
      <div v-if="redoOpenItem.missedPoints?.length" class="redo-hints">
        <span>上次遗漏要点（建议优先补齐）：</span>
        <ul>
          <li v-for="(pt, idx) in redoOpenItem.missedPoints" :key="`redo-miss-${idx}`">{{ safeText(pt) }}</li>
        </ul>
      </div>
      <p v-if="redoOpenItem.actionableTip" class="redo-tip-line">{{ safeText(redoOpenItem.actionableTip) }}</p>
      <textarea
        v-model="redoAnswerText"
        rows="4"
        :maxlength="ANSWER_MAX_LENGTH"
        :disabled="redoSubmitting"
        placeholder="结合上面的遗漏要点重新组织你的回答（例如补齐个人主导动作、量化指标和取舍）..."
      ></textarea>
      <p v-if="redoError" class="redo-error">{{ safeText(redoError) }}</p>
      <div v-if="redoResult" class="redo-result-box">
        <strong>
          重练完成：{{ formatScoreText(redoResult.previous_score) }} -> {{ formatScoreText(redoResult.score) }}
          （{{ formatScoreDelta(redoResult.score_delta) }}）
        </strong>
        <p v-if="redoResult.newly_covered_points?.length">
          本次新补齐：{{ safeJoin(redoResult.newly_covered_points) }}
        </p>
        <p v-else-if="redoResult.feedback">{{ safeText(redoResult.feedback) }}</p>
      </div>
      <div class="redo-drawer-actions">
        <button
          type="button"
          class="btn-primary"
          :disabled="!redoAnswerText.trim() || redoSubmitting"
          @click="submitRedoAnswer"
        >
          {{ redoSubmitting ? '深度模型重评中...' : '提交重练并对比得分' }}
        </button>
        <button type="button" class="btn-secondary" :disabled="redoSubmitting" @click="closeRedoDrawer">关闭</button>
      </div>
    </div>

    <AiConfigErrorNotice v-if="!preparing && !loadError && streamError" :error="safeText(streamError)" class="interview-error-notice" />

    <div v-if="!preparing && !loadError && !finished" class="input-area">
      <textarea
        v-model="answer"
        aria-label="面试回答"
        placeholder="输入你的回答..."
        rows="3"
        :maxlength="ANSWER_MAX_LENGTH"
        :disabled="thinking"
        @focus="mobileFocusOpen = false"
        @keydown.enter.exact.prevent="handleSubmit"
        @keydown.shift.enter.exact="null"
      ></textarea>
      <div class="answer-input-meta">
        <span :class="{ danger: answerTooLong }">{{ answerLength }}/{{ ANSWER_MAX_LENGTH }}</span>
        <span v-if="answerTooLong" class="danger">回答超过字数上限，请压缩后提交。</span>
        <span v-else-if="streamStatus">{{ safeText(streamStatus) }}</span>
      </div>
      <div class="input-actions">
        <button class="btn-primary" :disabled="!answer.trim() || answerTooLong || thinking" @click="handleSubmit">
          {{ thinking ? '评估中...' : '发送 (Enter)' }}
        </button>
        <button v-if="thinking" class="btn-secondary" type="button" @click="cancelCurrentAnswerStream">
          停止等待
        </button>
      </div>
    </div>

    <div v-if="!preparing && !loadError && finished" class="input-area finished">
      <p>面试已结束</p>
      <router-link
        :to="`/interview/${interviewId}/report`"
        class="btn-primary"
        style="display:inline-block;padding:10px 24px;color:white;border-radius:8px"
      >
        查看评估报告
      </router-link>
    </div>
      </section>

      <aside class="interview-right-panel" aria-label="评分记录">
        <section class="score-history-card" :class="{ collapsed: scorePanelCollapsed }">
          <button class="score-history-header" type="button" @click="scorePanelCollapsed = !scorePanelCollapsed">
            <span>评分记录</span>
            <strong>{{ scorePanelCollapsed ? '展开' : '收起' }}</strong>
          </button>
          <div v-if="!scorePanelCollapsed" class="score-history-body">
            <p v-if="!roundScoreHistory.length" class="score-history-empty">
              回答一题后，这里会显示每轮评分和可展开详情。
            </p>
            <article v-for="item in roundScoreHistory" :key="item.id" class="score-history-item">
              <button
                class="score-history-summary"
                type="button"
                :aria-expanded="!!expandedScoreItems[item.id]"
                @click="toggleScoreItem(item.id)"
              >
                <span>{{ item.label }}</span>
                <strong>{{ formatScoreText(item.score) }}</strong>
              </button>
              <div class="score-quality-row">
                <span class="score-quality-badge" :class="`quality-${item.evaluationQuality || 'unknown'}`">
                  {{ evaluationQualityLabel(item.evaluationQuality) }}
                </span>
                <button
                  v-if="Number.isInteger(Number(item.questionIndex))"
                  class="score-redo-btn"
                  type="button"
                  @click="openRedoDrawer(item)"
                >
                  {{ item.redoCount > 0 ? `重练 (${item.redoCount})` : '单题重练' }}
                </button>
                <button
                  v-if="canRetryRound(item)"
                  class="score-retry-btn"
                  type="button"
                  :disabled="!!reevaluatingScoreIds[item.id]"
                  @click="handleReevaluateScore(item)"
                >
                  {{ reevaluatingScoreIds[item.id] ? '重评中...' : '重试高质量评分' }}
                </button>
              </div>
              <p v-if="item.feedback" class="score-history-feedback">{{ safeText(item.feedback) }}</p>
              <div v-if="expandedScoreItems[item.id]" class="score-history-detail">
                <p v-if="item.questionTargetGap">
                  <b>验证重点：</b>{{ safeText(item.questionTargetGap) }}
                </p>
                <ul v-if="item.unresolvedGaps.length">
                  <li v-for="(gap, index) in item.unresolvedGaps" :key="`score-gap-${item.id}-${index}`">
                    {{ safeText(gap) }}
                  </li>
                </ul>
                <ul v-if="item.points.length">
                  <li v-for="(point, index) in item.points" :key="`score-point-${item.id}-${index}`">
                    {{ safeText(point) }}
                  </li>
                </ul>
              </div>
            </article>
          </div>
        </section>
      </aside>
    </div>
  </div>
</template>

<script setup>
import { computed, nextTick, onBeforeUnmount, onMounted, ref } from 'vue'
import { useRoute } from 'vue-router'
import { useAuthStore } from '../stores/auth'
import { getMessages, redoQuestionAnswer, reevaluateAnswer, submitAnswerStream } from '../api/interview'
import AiConfigErrorNotice from '../components/AiConfigErrorNotice.vue'
import { isAiConfigError } from '../utils/aiConfigError'
import { getInterviewDifficultyProfile } from '../utils/interviewDifficulty'
import {
  formatScoreText,
  evaluationQualityLabel,
  canRetryRound,
  normalizeRoundSummary as normalizeRoundSummaryData,
  formatDeltaLabel,
  formatConfidenceLevel,
  hasInternalPromptLeak,
  renderContent,
  safeText,
  formatStreamError,
  safeJoin,
  withTimeout
} from '../utils/interviewRound'

const route = useRoute()
const authStore = useAuthStore()
const interviewId = route.params.id
const ANSWER_MAX_LENGTH = 5000

const messages = ref([])
const mobileFocusOpen = ref(false)
const answer = ref('')
const thinking = ref(false)
const finished = ref(false)
const currentIndex = ref(0)
const totalQuestions = ref(5)
const chatArea = ref(null)
const streamingText = ref('')
const streamError = ref('')
const streamStatus = ref('')
const activeAnswerController = ref(null)
const loadError = ref('')
const latestRoundSummary = ref(null)
const roundSummaryExpanded = ref(false)
const roundSummaryDismissed = ref(true)
const roundScoreHistory = ref([])
const scorePanelCollapsed = ref(false)
const expandedScoreItems = ref({})
const reevaluatingScoreIds = ref({})
const thinkingElapsed = ref(0)
const thinkingStageIndex = ref(1)
const thinkingModelLabel = ref('DeepSeek V4 Pro')
let thinkingTimer = null
const redoOpenItem = ref(null)
const redoAnswerText = ref('')
const redoSubmitting = ref(false)
const redoError = ref('')
const redoResult = ref(null)
const interviewMeta = ref(null)
const loadErrorIsAiConfig = computed(() => isAiConfigError(loadError.value))
const answerLength = computed(() => answer.value.length)
const answerTooLong = computed(() => answerLength.value > ANSWER_MAX_LENGTH)
const panelRoleHints = ['岗位匹配', '经历追问', '沟通表达', '证据核查', '改进建议']

const preparing = ref(true)
const preparePercent = ref(0)
const prepareTips = [
  '请做好准备，保持冷静和自信',
  '回答时尽量结合你的实习、社团或课程项目经历',
  '注意条理清晰，分点作答',
  '面试官会根据你的简历证据继续追问'
]
const prepareTip = ref(prepareTips[0])

const userAvatar = computed(() => authStore.userAvatar || '')
const avatarError = ref(false)
const userInitial = computed(() => {
  const name = authStore.userName || ''
  return name.charAt(0).toUpperCase() || '我'
})
const interviewMode = computed(() => interviewMeta.value?.interviewMode || route.query.mode || 'single')
const isPanelMode = computed(() => interviewMode.value === 'panel')
const difficultyProfile = computed(() => getInterviewDifficultyProfile(
  interviewMeta.value?.difficulty || route.query.difficulty || 'medium',
  interviewMeta.value?.difficultyProfile || null
))
const trainingFocus = computed(() => {
  const items = interviewMeta.value?.trainingFocus
  return Array.isArray(items) ? items.slice(0, 3) : []
})
const highRiskClaims = computed(() => {
  const items = interviewMeta.value?.highRiskClaims
  return Array.isArray(items) ? items.slice(0, 3) : []
})
const blueprintEvidenceSummary = computed(() => {
  const items = interviewMeta.value?.blueprintEvidenceSummary
  return Array.isArray(items) ? items.slice(0, 3) : []
})
const hasBlueprintCard = computed(() => {
  return trainingFocus.value.length || highRiskClaims.value.length || blueprintEvidenceSummary.value.length
})
const interviewModeLabel = computed(() => {
  return interviewMode.value === 'panel' ? '多角色协同评估' : '单面试官模式'
})
const panelFallbackNotice = computed(() => {
  const meta = interviewMeta.value || {}
  if (meta.requestedInterviewMode === 'panel' && meta.effectiveInterviewMode === 'single') {
    return '你请求了多面试官模式，但启动阶段已自动降级为单面试官；建议稍后重试多面试官模式。'
  }
  if (meta.interviewMode === 'panel' && meta.panelGenerationStrategy === 'deterministic_start_fallback') {
    return '多面试官已启用；启动阶段使用快速兜底题目，后续答题仍会走多角色协同评估。'
  }
  return ''
})
const normalizeRoundSummary = (data) => normalizeRoundSummaryData(data, { panelMode: isPanelMode.value })
const roundSummaryScoreText = computed(() => {
  const value = latestRoundSummary.value?.score
  return formatScoreText(value)
})

function scoreSummaryId(summary) {
  const index = Number(summary?.questionIndex)
  if (Number.isInteger(index) && index >= 0) return `round-${index + 1}`
  return `round-${roundScoreHistory.value.length + 1}`
}

function upsertRoundSummary(summary, options = {}) {
  if (!summary) return
  const id = scoreSummaryId(summary)
  const index = Number(summary.questionIndex)
  const label = Number.isInteger(index) && index >= 0 ? `第 ${index + 1} 题` : `第 ${roundScoreHistory.value.length + 1} 题`
  const item = { ...summary, id, label }
  const existing = roundScoreHistory.value.findIndex(entry => entry.id === id)
  if (existing >= 0) {
    roundScoreHistory.value.splice(existing, 1, item)
  } else {
    roundScoreHistory.value.push(item)
  }
  if (options.setLatest !== false || latestRoundSummary.value?.id === id) {
    latestRoundSummary.value = item
  }
  return item
}

function toggleScoreItem(id) {
  expandedScoreItems.value = {
    ...expandedScoreItems.value,
    [id]: !expandedScoreItems.value[id]
  }
}

function checklistStatusLabel(status) {
  if (status === 'covered') return '已命中'
  if (status === 'missed') return '待补齐'
  return '部分命中'
}

function formatScoreDelta(delta) {
  const num = Number(delta)
  if (!Number.isFinite(num)) return '0.0'
  return num >= 0 ? `+${num.toFixed(1)}` : num.toFixed(1)
}

function startThinkingTimer() {
  stopThinkingTimer()
  thinkingElapsed.value = 0
  thinkingStageIndex.value = 1
  thinkingTimer = setInterval(() => {
    thinkingElapsed.value += 1
    if (thinkingElapsed.value >= 8 && thinkingStageIndex.value < 3) {
      thinkingStageIndex.value = 3
    } else if (thinkingElapsed.value >= 2 && thinkingStageIndex.value < 2) {
      thinkingStageIndex.value = 2
    }
  }, 1000)
}

function stopThinkingTimer() {
  if (thinkingTimer) {
    clearInterval(thinkingTimer)
    thinkingTimer = null
  }
}

function openRedoDrawer(item) {
  if (!item || !Number.isInteger(Number(item.questionIndex))) return
  redoOpenItem.value = item
  redoError.value = ''
  redoResult.value = null
  const existingMsg = [...messages.value]
    .reverse()
    .find(msg => msg.role === 'candidate' && Number(msg.question_index ?? msg.questionIndex) === Number(item.questionIndex))
  redoAnswerText.value = existingMsg?.content || ''
}

function closeRedoDrawer() {
  redoOpenItem.value = null
  redoAnswerText.value = ''
  redoError.value = ''
  redoResult.value = null
}

async function submitRedoAnswer() {
  const target = redoOpenItem.value
  const text = redoAnswerText.value.trim()
  if (!target || !text || redoSubmitting.value) return
  const questionIndex = Number(target.questionIndex)
  if (!Number.isInteger(questionIndex) || questionIndex < 0) return
  redoSubmitting.value = true
  redoError.value = ''
  redoResult.value = null
  try {
    const result = await redoQuestionAnswer(interviewId, questionIndex, text)
    redoResult.value = result
    const nextSummary = normalizeRoundSummary(result)
    const updated = upsertRoundSummary(nextSummary, { setLatest: false })
    if (updated) {
      redoOpenItem.value = updated
      if (latestRoundSummary.value?.id === updated.id) {
        latestRoundSummary.value = updated
        roundSummaryExpanded.value = true
        roundSummaryDismissed.value = false
      }
    }
    const candidate = [...messages.value]
      .reverse()
      .find(msg => msg.role === 'candidate' && Number(msg.question_index ?? msg.questionIndex) === questionIndex)
    if (candidate) {
      candidate.content = text
      candidate.score = result.score
      candidate.feedback = result.feedback
    }
  } catch (error) {
    redoError.value = error?.message || '单题重练评估失败，请稍后重试。'
  } finally {
    redoSubmitting.value = false
  }
}

onBeforeUnmount(() => {
  stopThinkingTimer()
})

async function handleReevaluateScore(item) {
  const questionIndex = Number(item?.questionIndex)
  if (!Number.isInteger(questionIndex) || questionIndex < 0) return
  streamError.value = ''
  reevaluatingScoreIds.value = {
    ...reevaluatingScoreIds.value,
    [item.id]: true
  }
  try {
    const result = await reevaluateAnswer(interviewId, questionIndex)
    const nextSummary = normalizeRoundSummary(result)
    const updatedSummary = upsertRoundSummary(nextSummary, { setLatest: false })
    const candidate = [...messages.value]
      .reverse()
      .find(msg => msg.role === 'candidate' && Number(msg.question_index ?? msg.questionIndex) === questionIndex)
    if (candidate) {
      candidate.score = result.score
      candidate.feedback = result.feedback
    }
    if (latestRoundSummary.value?.id === updatedSummary?.id) {
      latestRoundSummary.value = updatedSummary
      roundSummaryDismissed.value = false
    }
  } catch (error) {
    streamError.value = error?.message || '重新评分失败，请稍后重试。'
  } finally {
    const next = { ...reevaluatingScoreIds.value }
    delete next[item.id]
    reevaluatingScoreIds.value = next
  }
}

function loadInterviewMeta() {
  const storageKey = `interview_meta_${interviewId}`
  let storedMeta = null
  try {
    storedMeta = JSON.parse(sessionStorage.getItem(storageKey) || 'null')
  } catch (e) {
    storedMeta = null
  }

  const queryMode = typeof route.query.mode === 'string' ? route.query.mode : ''
  const queryDifficulty = typeof route.query.difficulty === 'string' ? route.query.difficulty : ''
  const queryTotal = Number(route.query.total || 0)
  interviewMeta.value = {
    ...(storedMeta || {}),
    interviewMode: queryMode || storedMeta?.interviewMode || 'single',
    difficulty: queryDifficulty || storedMeta?.difficulty || storedMeta?.difficultyProfile?.level || 'medium',
    totalQuestions: queryTotal || storedMeta?.totalQuestions || totalQuestions.value
  }

  if (interviewMeta.value.totalQuestions) {
    totalQuestions.value = Number(interviewMeta.value.totalQuestions)
  }
}

function hydrateMessages(data) {
  const msgList = Array.isArray(data) ? data : (data?.items || data || [])
  const safeList = Array.isArray(msgList) ? msgList : []
  if (!Array.isArray(data) && data && typeof data === 'object') {
    if (Number.isInteger(Number(data.total_questions)) && Number(data.total_questions) > 0) {
      totalQuestions.value = Number(data.total_questions)
    }
    if (Number.isInteger(Number(data.current_question_index)) && Number(data.current_question_index) >= 0) {
      currentIndex.value = Number(data.current_question_index)
    }
    if (data.status === 'completed') {
      finished.value = true
    }
    const nextDifficulty = data.difficulty_profile?.level || data.difficulty
    if (nextDifficulty || data.interview_mode) {
      interviewMeta.value = {
        ...(interviewMeta.value || {}),
        interviewMode: data.interview_mode || interviewMeta.value?.interviewMode || 'single',
        difficulty: nextDifficulty || interviewMeta.value?.difficulty || 'medium',
        difficultyProfile: data.difficulty_profile || interviewMeta.value?.difficultyProfile || null,
        companyArchetype: data.company_archetype || interviewMeta.value?.companyArchetype || '',
        questionStrategySummary: data.question_strategy_summary || interviewMeta.value?.questionStrategySummary || '',
        rubricSummary: data.rubric_summary || interviewMeta.value?.rubricSummary || '',
        totalQuestions: totalQuestions.value
      }
    }
  }
  messages.value = safeList.map(item => ({
    role: item.role,
    content: item.content,
    question_index: item.question_index,
    score: item.score,
    feedback: item.feedback,
    evaluation_quality: item.evaluation_quality,
    evaluation_mode: item.evaluation_mode,
    fallback_reason: item.fallback_reason
  }))
  const latestScored = [...safeList]
    .reverse()
    .find(item => item.role === 'candidate' && ((item.score !== null && item.score !== undefined) || item.feedback))
  if (latestScored) {
    latestRoundSummary.value = normalizeRoundSummary({
      question_index: latestScored.question_index,
      question_text: latestScored.question_text,
      score: latestScored.score,
      feedback: latestScored.feedback || '上一轮回答已有评分反馈。',
      rubric_checklist: latestScored.rubric_checklist || [],
      covered_points: latestScored.covered_points || [],
      missed_points: latestScored.missed_points || [],
      actionable_tip: latestScored.actionable_tip || '',
      redo_count: latestScored.redo_count || 0,
      evaluation_quality: latestScored.evaluation_quality,
      evaluation_mode: latestScored.evaluation_mode,
      fallback_reason: latestScored.fallback_reason,
      answer_memory_summary: latestScored.answer_memory_summary,
      evidence_summary: [],
      unresolved_gaps: [],
      evidence_strength_delta: [],
      claim_confidence_change: [],
      question_target_evidence: []
    })
    roundSummaryExpanded.value = false
    roundSummaryDismissed.value = false
  } else {
    latestRoundSummary.value = null
    roundSummaryExpanded.value = false
    roundSummaryDismissed.value = true
  }
  roundScoreHistory.value = []
  safeList
    .filter(item => item.role === 'candidate' && ((item.score !== null && item.score !== undefined) || item.feedback))
    .forEach(item => {
      upsertRoundSummary(normalizeRoundSummary({
        question_index: item.question_index,
        question_text: item.question_text,
        score: item.score,
        feedback: item.feedback || '上一轮回答已有评分反馈。',
        rubric_checklist: item.rubric_checklist || [],
        covered_points: item.covered_points || [],
        missed_points: item.missed_points || [],
        actionable_tip: item.actionable_tip || '',
        redo_count: item.redo_count || 0,
        evaluation_quality: item.evaluation_quality,
        evaluation_mode: item.evaluation_mode,
        fallback_reason: item.fallback_reason,
        answer_memory_summary: item.answer_memory_summary,
        evidence_summary: [],
        unresolved_gaps: [],
        evidence_strength_delta: [],
        claim_confidence_change: [],
        question_target_evidence: []
      }))
    })
  if (roundScoreHistory.value.length) {
    latestRoundSummary.value = roundScoreHistory.value[roundScoreHistory.value.length - 1]
  }
  const indices = safeList.map(item => item.question_index).filter(index => index != null)
  if (indices.length && !finished.value) {
    currentIndex.value = Math.max(...indices)
  }
  if (currentIndex.value >= totalQuestions.value) {
    finished.value = true
  }
  return safeList
}

function scrollToBottom() {
  nextTick(() => {
    if (chatArea.value) {
      chatArea.value.scrollTop = chatArea.value.scrollHeight
    }
  })
}

async function reloadMessages() {
  try {
    const data = await getMessages(interviewId)
    loadError.value = ''
    hydrateMessages(data)
    nextTick(scrollToBottom)
  } catch (e) {
    console.error('加载消息失败:', e)
    loadError.value = e.message || '面试记录不存在、已被删除，或当前账号无权访问。'
  }
}

onMounted(async () => {
  loadInterviewMeta()

  let tipIdx = 0
  const tipTimer = setInterval(() => {
    tipIdx = (tipIdx + 1) % prepareTips.length
    prepareTip.value = prepareTips[tipIdx]
  }, 1500)

  const barTimer = setInterval(() => {
    if (preparePercent.value < 90) preparePercent.value += 2
  }, 100)

  await reloadMessages()

  preparePercent.value = 100
  clearInterval(barTimer)
  clearInterval(tipTimer)
  setTimeout(() => {
    preparing.value = false
  }, 600)
  nextTick(scrollToBottom)
})

async function handleSubmit() {
  if (!answer.value.trim() || thinking.value) return
  if (answerTooLong.value) {
    streamError.value = `回答不能超过 ${ANSWER_MAX_LENGTH} 字，请压缩后提交。`
    return
  }

  const myAnswer = answer.value.trim()
  answer.value = ''
  const optimisticMessage = { role: 'candidate', content: myAnswer, question_index: currentIndex.value, pending: true }
  messages.value.push(optimisticMessage)
  scrollToBottom()
  thinking.value = true
  startThinkingTimer()
  streamingText.value = ''
  streamError.value = ''
  streamStatus.value = ''
  roundSummaryExpanded.value = false
  roundSummaryDismissed.value = true
  let rawStreamText = ''
  let answerPersisted = false
  const streamController = new AbortController()
  activeAnswerController.value = streamController

  try {
    await submitAnswerStream(
      interviewId,
      myAnswer,
      currentIndex.value,
      chunk => {
        rawStreamText += chunk
        let display = rawStreamText
          .replace(/```json\s*\{[\s\S]*?\}\s*```/g, '')
          .replace(/\{[^{}]*"score"\s*:\s*[\d.]+[^{}]*\}/g, '')
        display = display.replace(/```json[\s\S]*$/g, '')
        display = display.replace(/\{[^}]*$/g, match => {
          return /["']?score/.test(match) || /^\{\s*$/.test(match) ? '' : match
        })
        streamingText.value = display.trim()
        scrollToBottom()
      },
      data => {
        answerPersisted = true
        const roundSummary = normalizeRoundSummary(data)
        upsertRoundSummary(roundSummary)
        roundSummaryExpanded.value = Boolean(roundSummary?.rubricChecklist?.length || roundSummary?.missedPoints?.length)
        roundSummaryDismissed.value = false

        if (rawStreamText.trim()) {
          const displayText = rawStreamText
            .replace(/```json\s*\{[\s\S]*?\}\s*```/g, '')
            .replace(/\{[^{}]*"score"\s*:\s*[\d.]+[^{}]*\}/g, '')
            .trim()
          if (displayText) {
            messages.value.push({ role: 'interviewer', content: displayText, score: data.score })
          }
        }

        streamingText.value = ''
        streamStatus.value = ''
        rawStreamText = ''

        const lastCandidate = [...messages.value].reverse().find(item => item.role === 'candidate')
        if (lastCandidate) {
          lastCandidate.score = data.score
        }

        if (data.is_finished) {
          finished.value = true
        } else if (data.next_question) {
          currentIndex.value = data.question_index + 1
          messages.value.push({ role: 'interviewer', content: data.next_question })
        }
        scrollToBottom()
      },
      data => {
        streamStatus.value = data?.content || ''
        if (data?.model) thinkingModelLabel.value = data.model
        if (Number.isInteger(Number(data?.stage_index))) {
          thinkingStageIndex.value = Math.max(thinkingStageIndex.value, Number(data.stage_index))
        }
        if (Number.isFinite(Number(data?.elapsed_seconds))) {
          thinkingElapsed.value = Math.max(thinkingElapsed.value, Number(data.elapsed_seconds))
        }
      },
      { controller: streamController }
    )
  } catch (e) {
    thinking.value = false
    streamStatus.value = ''
    streamingText.value = ''
    streamError.value = formatStreamError(e)
    const optimisticIndex = messages.value.indexOf(optimisticMessage)
    if (optimisticIndex >= 0) {
      messages.value.splice(optimisticIndex, 1)
    }
    try {
      const data = await withTimeout(getMessages(interviewId), 8000, '刷新面试记录超时')
      const msgList = Array.isArray(data) ? data : (data?.items || data || [])
      const safeList = Array.isArray(msgList) ? msgList : []
      answerPersisted = answerPersisted || safeList.some(item => item.role === 'candidate' && item.content === myAnswer)
      hydrateMessages(data)
    } catch (refreshError) {
      console.error('Refresh interview messages after stream failure failed:', refreshError)
    }
    if (!answerPersisted) {
      answer.value = myAnswer
    }
    messages.value.push({ role: 'interviewer', content: `出错了：${safeText(streamError.value)}` })
    scrollToBottom()
  } finally {
    stopThinkingTimer()
    thinking.value = false
    streamStatus.value = ''
    if (activeAnswerController.value === streamController) {
      activeAnswerController.value = null
    }
  }
}

function cancelCurrentAnswerStream() {
  if (!activeAnswerController.value) return
  streamStatus.value = '已停止等待，正在恢复输入状态。'
  activeAnswerController.value.abort()
}

</script>

<style scoped>
.interview-page {
  display: flex;
  flex-direction: column;
  height: calc(100dvh - 73px);
  min-height: 520px;
  width: 100%;
  max-width: 1480px;
  margin: 0 auto;
  background: #f8fafc;
}

.interview-workspace {
  flex: 1;
  min-height: 0;
  display: grid;
  grid-template-columns: minmax(220px, 280px) minmax(0, 1fr) minmax(260px, 320px);
  gap: 14px;
  padding: 16px 20px;
}

.interview-left-panel,
.interview-right-panel,
.interview-center-panel {
  min-height: 0;
  min-width: 0;
}

.interview-left-panel,
.interview-right-panel {
  overflow-y: auto;
}

.interview-center-panel {
  display: flex;
  flex-direction: column;
  overflow: hidden;
  border: 1px solid #e5e7eb;
  border-radius: 16px;
  background: #ffffff;
  box-shadow: 0 10px 24px rgba(15, 23, 42, 0.04);
}

.interview-load-error {
  margin: 18px 20px;
  padding: 24px;
}

.interview-load-error h2 {
  font-size: 18px;
  margin-bottom: 8px;
  color: #111827;
}

.interview-load-error p {
  color: #6b7280;
  line-height: 1.7;
}

.load-error-actions {
  display: flex;
  gap: 10px;
  margin-top: 16px;
  flex-wrap: wrap;
}

.interview-error-notice {
  flex-shrink: 0;
  margin: 8px 16px;
}

.prepare-overlay {
  position: fixed;
  inset: 0;
  background: #f5f7fa;
  display: flex;
  align-items: center;
  justify-content: center;
  z-index: 200;
}

.prepare-card {
  text-align: center;
  padding: 40px;
}

.ai-face-large {
  animation: faceFloat 2s ease-in-out infinite;
}

@keyframes faceFloat {
  0%,
  100% {
    transform: translateY(0);
  }
  50% {
    transform: translateY(-8px);
  }
}

.prepare-title {
  margin-top: 20px;
  font-size: 20px;
}

.prepare-tip {
  color: #6b7280;
  margin-top: 8px;
  font-size: 14px;
}

.prepare-subtitle {
  color: #9ca3af;
  font-size: 12px;
  margin-top: 8px;
}

.prepare-progress {
  width: 280px;
  height: 6px;
  background: #e5e7eb;
  border-radius: 3px;
  margin: 16px auto 0;
  overflow: hidden;
}

.prepare-bar {
  height: 100%;
  background: linear-gradient(90deg, #4f46e5, #7c3aed);
  border-radius: 3px;
  transition: width 0.3s ease;
}

.interview-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 12px 20px;
  background: white;
  border-bottom: 1px solid #e5e7eb;
  font-size: 14px;
  font-weight: 600;
}

.header-brand {
  display: flex;
  align-items: center;
  gap: 8px;
}

.progress {
  color: #6b7280;
  font-weight: 400;
}

.blueprint-card {
  margin: 16px 20px 0;
  padding: 14px 16px;
  border-radius: 14px;
  background: #ffffff;
  border: 1px solid #e5e7eb;
  box-shadow: 0 10px 24px rgba(15, 23, 42, 0.04);
}

.interview-left-panel .blueprint-card,
.interview-left-panel .difficulty-status-card,
.interview-left-panel .panel-status-card {
  margin: 0 0 12px;
}

.blueprint-card-top {
  display: flex;
  justify-content: space-between;
  gap: 12px;
  align-items: flex-start;
}

.blueprint-card-note {
  margin-top: 6px;
  font-size: 13px;
  line-height: 1.7;
  color: #6b7280;
}

.blueprint-mode-chip {
  flex-shrink: 0;
  padding: 4px 10px;
  border-radius: 999px;
  background: #ecfeff;
  color: #0f766e;
  font-size: 12px;
  font-weight: 600;
}

.blueprint-list {
  margin: 12px 0 0 18px;
  padding: 0;
  color: #374151;
  font-size: 13px;
  line-height: 1.7;
}

.blueprint-list.compact {
  margin-top: 8px;
}

.blueprint-risk-block {
  margin-top: 12px;
  padding-top: 12px;
  border-top: 1px solid #eef2ff;
}

.blueprint-subtitle {
  font-size: 13px;
  font-weight: 600;
  color: #312e81;
}

.blueprint-evidence {
  margin-top: 12px;
  font-size: 12px;
  line-height: 1.7;
  color: #6b7280;
}

.difficulty-status-card {
  margin: 12px 20px 0;
  padding: 12px 14px;
  border-radius: 12px;
  background: #f8fafc;
  border: 1px solid #e2e8f0;
  display: grid;
  gap: 4px;
}

.difficulty-status-card strong {
  color: #111827;
  font-size: 14px;
}

.difficulty-status-card span,
.difficulty-status-card em {
  color: #475569;
  font-size: 12px;
  line-height: 1.55;
  font-style: normal;
}

.panel-status-card {
  margin: 16px 20px 0;
  padding: 14px 16px;
  border-radius: 14px;
  background: linear-gradient(135deg, rgba(79, 70, 229, 0.08), rgba(16, 185, 129, 0.08));
  border: 1px solid rgba(79, 70, 229, 0.1);
}

.panel-status-top {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
}

.panel-status-note {
  margin-top: 6px;
  font-size: 13px;
  line-height: 1.7;
  color: #4b5563;
}

.panel-status-chip {
  flex-shrink: 0;
  padding: 4px 10px;
  border-radius: 999px;
  background: #eef2ff;
  color: #4338ca;
  font-size: 12px;
  font-weight: 600;
}

.panel-role-tags {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin-top: 12px;
}

.panel-role-tag {
  padding: 4px 10px;
  border-radius: 999px;
  background: rgba(255, 255, 255, 0.82);
  border: 1px solid rgba(79, 70, 229, 0.08);
  color: #374151;
  font-size: 12px;
}

.panel-fallback-note {
  margin: 10px 0 0;
  padding: 8px 10px;
  border-radius: 8px;
  background: rgba(255, 255, 255, 0.72);
  color: #374151;
  font-size: 12px;
  line-height: 1.6;
}

.round-summary {
  margin-top: 12px;
  padding-top: 12px;
  border-top: 1px solid rgba(79, 70, 229, 0.08);
}

.round-summary summary {
  cursor: pointer;
  font-size: 13px;
  font-weight: 600;
  color: #312e81;
}

.round-summary-feedback {
  margin-top: 10px;
  font-size: 13px;
  line-height: 1.7;
  color: #374151;
}

.round-summary-list {
  list-style: none;
  padding: 0;
  margin: 10px 0 0;
}

.round-summary-list li {
  position: relative;
  padding-left: 14px;
  margin-bottom: 6px;
  font-size: 13px;
  line-height: 1.7;
  color: #4b5563;
}

.round-summary-list li::before {
  content: '•';
  position: absolute;
  left: 0;
  color: #6d28d9;
}

.round-summary-list.compact {
  margin-top: 14px;
}

.round-loop-feedback {
  margin: 0 0 10px;
  font-size: 13px;
  line-height: 1.7;
  color: #1f2937;
}

.round-loop-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(220px, 1fr));
  gap: 12px;
  margin-top: 12px;
}

.round-loop-block {
  padding: 12px;
  border-radius: 12px;
  background: rgba(255, 255, 255, 0.82);
  border: 1px solid rgba(14, 165, 233, 0.12);
}

.round-loop-title {
  margin: 0;
  font-size: 12px;
  font-weight: 600;
  color: #0f172a;
}

.round-loop-text {
  margin-top: 8px;
  font-size: 13px;
  line-height: 1.7;
  color: #374151;
}

.round-loop-list {
  margin: 8px 0 0 16px;
  padding: 0;
  font-size: 13px;
  line-height: 1.7;
  color: #374151;
}

.round-loop-inline-note {
  margin-top: 6px;
  display: block;
  font-size: 12px;
  line-height: 1.7;
  color: #6b7280;
}

.chat-area {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  padding: 20px;
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.round-feedback-panel {
  flex-shrink: 0;
  margin: 0 20px 10px;
  border: 1px solid rgba(14, 165, 233, 0.16);
  border-radius: 12px;
  background: #f8fbff;
  box-shadow: 0 8px 20px rgba(15, 23, 42, 0.06);
}

.round-feedback-bar {
  display: flex;
  justify-content: space-between;
  gap: 12px;
  align-items: center;
  padding: 10px 12px;
}

.round-feedback-main {
  min-width: 0;
  display: flex;
  align-items: center;
  gap: 10px;
  color: #1f2937;
  font-size: 13px;
}

.round-feedback-main strong {
  flex-shrink: 0;
  color: #0f172a;
}

.round-feedback-main span {
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
  color: #4b5563;
}

.round-feedback-actions {
  flex-shrink: 0;
  display: flex;
  align-items: center;
  gap: 8px;
}

.round-feedback-btn,
.round-feedback-close {
  border: 0;
  cursor: pointer;
  font-family: inherit;
}

.round-feedback-btn {
  padding: 6px 10px;
  border-radius: 999px;
  background: #e0f2fe;
  color: #075985;
  font-size: 12px;
  font-weight: 700;
}

.round-feedback-close {
  width: 26px;
  height: 26px;
  border-radius: 50%;
  background: #eef2ff;
  color: #4b5563;
  font-size: 18px;
  line-height: 1;
}

.round-feedback-detail {
  max-height: 30vh;
  overflow-y: auto;
  padding: 0 12px 12px;
  border-top: 1px solid rgba(14, 165, 233, 0.12);
}

.interview-center-panel > .round-feedback-panel {
  display: none;
}

.score-history-card {
  border: 1px solid #e5e7eb;
  border-radius: 14px;
  background: #ffffff;
  box-shadow: 0 10px 24px rgba(15, 23, 42, 0.04);
  overflow: hidden;
}

.score-history-header,
.score-history-summary {
  width: 100%;
  border: 0;
  background: transparent;
  font-family: inherit;
  cursor: pointer;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  text-align: left;
}

.score-history-header {
  padding: 12px 14px;
  border-bottom: 1px solid #eef2ff;
  color: #0f172a;
  font-size: 14px;
  font-weight: 800;
}

.score-history-header strong {
  color: #075985;
  font-size: 12px;
}

.score-history-body {
  display: grid;
  gap: 10px;
  padding: 12px;
}

.score-history-empty {
  margin: 0;
  color: #64748b;
  font-size: 13px;
  line-height: 1.7;
}

.score-history-item {
  padding: 10px;
  border-radius: 12px;
  background: #f8fafc;
  border: 1px solid #e2e8f0;
}

.score-history-summary {
  color: #111827;
  font-size: 13px;
  font-weight: 700;
}

.score-history-summary strong {
  flex-shrink: 0;
  color: #4f46e5;
}

.score-history-feedback,
.score-history-detail {
  margin-top: 8px;
  color: #475569;
  font-size: 12px;
  line-height: 1.7;
}

.score-quality-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 8px;
  margin-top: 8px;
}

.score-quality-badge {
  display: inline-flex;
  align-items: center;
  border-radius: 999px;
  padding: 3px 8px;
  font-size: 12px;
  font-weight: 700;
  background: #e2e8f0;
  color: #334155;
}

.score-quality-badge.quality-high {
  background: #dcfce7;
  color: #166534;
}

.score-quality-badge.quality-repaired {
  background: #fef3c7;
  color: #92400e;
}

.score-quality-badge.quality-degraded {
  background: #fee2e2;
  color: #991b1b;
}

.score-retry-btn {
  border: 1px solid #cbd5e1;
  background: #fff;
  color: #0f172a;
  border-radius: 6px;
  padding: 4px 8px;
  font-size: 12px;
  font-weight: 700;
  cursor: pointer;
}

.score-retry-btn:disabled {
  cursor: not-allowed;
  opacity: 0.6;
}

.score-history-detail {
  max-height: 220px;
  overflow-y: auto;
  padding-top: 8px;
  border-top: 1px solid #e2e8f0;
}

.score-history-detail p {
  margin: 0 0 8px;
}

.score-history-detail ul {
  margin: 8px 0 0 16px;
  padding: 0;
}

.message {
  display: flex;
  align-items: flex-start;
  gap: 10px;
}

.message.interviewer {
  justify-content: flex-start;
}

.message.candidate {
  justify-content: flex-end;
}

.avatar-col {
  flex-shrink: 0;
  margin-top: 2px;
}

.ai-avatar {
  border-radius: 50%;
  filter: drop-shadow(0 1px 2px rgba(0, 0, 0, 0.1));
}

.ai-avatar.thinking {
  animation: avatarPulse 1.5s ease-in-out infinite;
}

@keyframes avatarPulse {
  0%,
  100% {
    filter: drop-shadow(0 0 0 rgba(79, 70, 229, 0));
  }
  50% {
    filter: drop-shadow(0 0 8px rgba(79, 70, 229, 0.4));
  }
}

.user-avatar {
  width: 36px;
  height: 36px;
  border-radius: 50%;
  object-fit: cover;
}

.user-avatar-placeholder {
  width: 36px;
  height: 36px;
  border-radius: 50%;
  background: linear-gradient(135deg, #4f46e5, #7c3aed);
  color: white;
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 14px;
  font-weight: 600;
}

.bubble {
  max-width: 70%;
  padding: 12px 16px;
  border-radius: 12px;
  font-size: 14px;
  line-height: 1.6;
}

.interviewer .bubble {
  background: white;
  border: 1px solid #e5e7eb;
  border-bottom-left-radius: 4px;
}

.candidate .bubble {
  background: #4f46e5;
  color: white;
  border-bottom-right-radius: 4px;
}

.bubble-content {
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}

.thinking-bubble {
  color: #6b7280;
  font-style: italic;
}

.stream-status-text {
  display: block;
  margin-top: 4px;
  color: #475569;
  font-size: 12px;
  font-style: normal;
}

.dot-animation .dots::after {
  content: '';
  animation: dots 1.5s steps(4, end) infinite;
}

@keyframes dots {
  0% {
    content: '';
  }
  25% {
    content: '.';
  }
  50% {
    content: '..';
  }
  75% {
    content: '...';
  }
  100% {
    content: '';
  }
}

.streaming-content {
  display: inline;
}

.cursor-blink {
  display: inline;
  animation: blink 0.8s step-end infinite;
  color: #4f46e5;
  font-size: 14px;
}

@keyframes blink {
  0%,
  100% {
    opacity: 1;
  }
  50% {
    opacity: 0;
  }
}

.bubble-score {
  margin-top: 8px;
  padding-top: 8px;
  border-top: 1px solid rgba(255, 255, 255, 0.2);
  font-size: 13px;
}

.interviewer .bubble-score {
  border-top-color: #e5e7eb;
}

.input-area {
  padding: 16px 20px;
  background: white;
  border-top: 1px solid #e5e7eb;
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto;
  gap: 12px;
  align-items: flex-end;
}

.input-area textarea {
  grid-column: 1 / 2;
  resize: none;
  font-family: inherit;
}

.answer-input-meta {
  grid-column: 1 / 2;
  margin-top: -6px;
  color: #64748b;
  display: flex;
  flex-wrap: wrap;
  justify-content: space-between;
  gap: 8px;
  font-size: 12px;
}

.answer-input-meta .danger {
  color: #dc2626;
  font-weight: 600;
}

.input-actions {
  grid-column: 2 / 3;
  grid-row: 1 / span 2;
  align-self: stretch;
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.input-actions .btn-primary,
.input-actions .btn-secondary {
  flex: 1;
}

.btn-secondary {
  border: 1px solid #cbd5e1;
  border-radius: 8px;
  background: #ffffff;
  color: #334155;
  cursor: pointer;
  font-family: inherit;
  font-weight: 700;
  padding: 10px 18px;
}

.btn-secondary:hover {
  background: #f8fafc;
}

.input-area.finished {
  display: flex;
  justify-content: center;
  align-items: center;
  padding: 24px;
  gap: 16px;
}

.input-area.finished p {
  font-size: 18px;
  font-weight: 600;
}

.mobile-focus-toggle { display: none; }
@media (max-width: 860px) {
  .mobile-focus-toggle { display: block; width: 100%; text-align: left; }
  #interview-focus-details.mobile-collapsed { display: none; }
  #interview-focus-details { max-height: 32dvh; overflow-y: auto; padding-top: 8px; }
  .interview-page {
    height: calc(var(--visual-viewport-height, 100dvh) - 64px);
    min-height: 0;
  }

  .interview-workspace {
    display: flex;
    flex-direction: column;
    padding: 8px;
    gap: 8px;
    overflow: hidden;
  }

  .interview-left-panel,
  .interview-right-panel {
    overflow: visible;
  }

  .interview-center-panel {
    flex: 1;
    min-height: 0;
    overflow: hidden;
  }
  .interview-left-panel { flex: 0 0 auto; }
  .chat-area { min-height: 0; padding: 12px; }
  .input-area { flex-shrink: 0; padding: 10px 12px calc(10px + env(safe-area-inset-bottom, 0px)); }
  .input-area textarea { min-height: 64px; max-height: 20dvh; }

  .interview-right-panel {
    display: none;
  }

  .interview-center-panel > .round-feedback-panel {
    display: block;
  }

  .interview-header {
    gap: 10px;
    flex-wrap: wrap;
  }

  .panel-status-top {
    flex-direction: column;
  }

  .bubble {
    max-width: 82%;
  }

  .input-area {
    display: flex;
    flex-direction: column;
    align-items: stretch;
  }

  .input-actions {
    width: 100%;
    flex-direction: row;
  }

  .answer-input-meta {
    margin-top: -4px;
  }

  .round-feedback-panel {
    margin: 0 12px 8px;
    flex-shrink: 1;
    min-height: 44px;
    max-height: 32%;
    overflow-y: auto;
  }

  .round-feedback-bar,
  .round-feedback-main {
    align-items: flex-start;
  }

  .round-feedback-bar {
    flex-direction: column;
  }

  .round-feedback-main {
    width: 100%;
    flex-direction: column;
    gap: 4px;
  }

  .round-feedback-main span {
    white-space: normal;
    display: -webkit-box;
    -webkit-line-clamp: 2;
    -webkit-box-orient: vertical;
  }

  .round-feedback-actions {
    width: 100%;
    justify-content: space-between;
  }

  .round-feedback-detail {
    max-height: 25vh;
  }
}

.thinking-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  flex-wrap: wrap;
}

.thinking-meta {
  font-size: 11px;
  color: #4f46e5;
  background: #eef2ff;
  padding: 2px 8px;
  border-radius: 999px;
  font-variant-numeric: tabular-nums;
}

.thinking-steps {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin: 8px 0 4px;
}

.thinking-step {
  font-size: 11px;
  padding: 2px 8px;
  border-radius: 999px;
  background: #f3f4f6;
  color: #6b7280;
}

.thinking-step.active {
  background: #eef2ff;
  color: #4338ca;
  font-weight: 600;
}

.thinking-step.done {
  background: #ecfdf5;
  color: #047857;
}

.score-redo-btn {
  padding: 4px 10px;
  font-size: 12px;
  border-radius: 6px;
  border: 1px solid #c7d2fe;
  background: #eef2ff;
  color: #3730a3;
  cursor: pointer;
}

.score-redo-btn:hover {
  background: #e0e7ff;
}

.rubric-checklist-box {
  margin-bottom: 12px;
  padding: 10px 12px;
  border-radius: 10px;
  background: #f8fafc;
  border: 1px solid #e2e8f0;
}

.rubric-checklist-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  flex-wrap: wrap;
  margin-bottom: 8px;
  font-size: 13px;
}

.redo-delta-pill {
  font-size: 12px;
  color: #047857;
  background: #ecfdf5;
  border: 1px solid #a7f3d0;
  padding: 2px 8px;
  border-radius: 999px;
  font-variant-numeric: tabular-nums;
}

.rubric-checklist-list {
  list-style: none;
  margin: 0;
  padding: 0;
  display: grid;
  gap: 6px;
}

.rubric-item {
  display: flex;
  align-items: flex-start;
  gap: 8px;
  font-size: 12px;
  line-height: 1.5;
}

.rubric-status-tag {
  flex-shrink: 0;
  padding: 1px 6px;
  border-radius: 4px;
  font-size: 11px;
  font-weight: 600;
}

.rubric-item.status-covered .rubric-status-tag {
  background: #ecfdf5;
  color: #047857;
}

.rubric-item.status-partial .rubric-status-tag {
  background: #fffbeb;
  color: #b45309;
}

.rubric-item.status-missed .rubric-status-tag {
  background: #fef2f2;
  color: #b91c1c;
}

.rubric-item-body {
  display: grid;
  gap: 2px;
  color: #334155;
}

.rubric-item-body strong {
  color: #0f172a;
}

.rubric-tip {
  margin: 8px 0 0;
  padding-top: 8px;
  border-top: 1px dashed #cbd5e1;
  font-size: 12px;
  color: #1e293b;
  line-height: 1.6;
}

.redo-drawer {
  flex-shrink: 0;
  margin: 0 16px 10px;
  padding: 12px 14px;
  border-radius: 12px;
  background: #f8fafc;
  border: 1px solid #c7d2fe;
  display: grid;
  gap: 8px;
}

.redo-drawer-head {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  gap: 10px;
}

.redo-drawer-question {
  margin: 4px 0 0;
  font-size: 13px;
  color: #334155;
}

.redo-hints {
  font-size: 12px;
  color: #991b1b;
  background: #fef2f2;
  padding: 8px 10px;
  border-radius: 8px;
}

.redo-hints ul {
  margin: 4px 0 0 16px;
  padding: 0;
}

.redo-tip-line {
  margin: 0;
  font-size: 12px;
  color: #3730a3;
}

.redo-drawer textarea {
  width: 100%;
  border: 1px solid #cbd5e1;
  border-radius: 8px;
  padding: 8px 10px;
  font-size: 13px;
  resize: vertical;
}

.redo-error {
  margin: 0;
  font-size: 12px;
  color: #dc2626;
}

.redo-result-box {
  padding: 8px 10px;
  border-radius: 8px;
  background: #ecfdf5;
  border: 1px solid #a7f3d0;
  color: #065f46;
  font-size: 12px;
  display: grid;
  gap: 4px;
}

.redo-drawer-actions {
  display: flex;
  gap: 8px;
}
</style>
