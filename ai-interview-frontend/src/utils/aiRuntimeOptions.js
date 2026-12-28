export const aiProviderOptions = [
  { value: 'deepseek', label: 'DeepSeek' },
  { value: 'openai', label: 'ChatGPT / OpenAI' }
]

export const aiProviderLabels = {
  deepseek: 'DeepSeek',
  openai: 'ChatGPT / OpenAI'
}

export const aiProviderDefaults = {
  deepseek: {
    baseUrl: 'https://api.deepseek.com',
    model: 'deepseek-v4-pro'
  },
  openai: {
    baseUrl: 'https://api.openai.com/v1',
    model: 'gpt-5.2-chat-latest'
  }
}

export const aiProviderModelOptions = {
  deepseek: [
    { value: 'deepseek-v4-pro', label: 'deepseek-v4-pro (深度高质量 · 推荐)' },
    { value: 'deepseek-flash', label: 'deepseek-flash (低延迟 / 低成本)' }
  ],
  openai: [
    { value: 'gpt-5.2-chat-latest', label: 'gpt-5.2-chat-latest' },
    { value: 'gpt-5.2', label: 'gpt-5.2' },
    { value: 'gpt-5-mini', label: 'gpt-5-mini' }
  ]
}

export function normalizeAiModel(provider, model) {
  const normalizedProvider = provider || 'deepseek'
  const raw = (model || '').trim()
  const cleaned = raw === 'deepseek-v4-flash' ? 'deepseek-flash' : raw
  if (normalizedProvider !== 'deepseek') {
    return cleaned || aiProviderDefaults.openai.model
  }
  const allowed = aiProviderModelOptions.deepseek.map(option => option.value)
  return allowed.includes(cleaned) ? cleaned : aiProviderDefaults.deepseek.model
}
