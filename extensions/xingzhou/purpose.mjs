// Correlation only. The server checks the authenticated principal, task cap and consent.
export const tasks=new Map()
export const name = 'xingzhou-request-purpose'
export const inject = ['deepseekLlmApiExtensions']

export function apply(ctx) {
  // DSH resolves the key from its immutable launch snapshot before tools run.
  delete process.env.DEEPSEEK_API_KEY
  for(const field of ['session','task']){
    ctx.deepseekLlmApiExtensions.registerHeader('x-deepseek-harness-xingzhou-'+field,{
      value({sessionId,purpose}){
        if(purpose===undefined && sessionId!=null)return tasks.get(String(sessionId))?.[field]
      }
    })
  }
  ctx.deepseekLlmApiExtensions.registerHeader('x-deepseek-harness-xingzhou-purpose', {
    value({purpose}) {
      if (typeof purpose==='string' && /^xz-distill\.[a-zA-Z0-9_-]{30}$/.test(purpose))return purpose
      if (purpose === 'xz-personal-memory')return 'personal-memory'
      if (purpose === undefined) return 'conversation'
      if (purpose === 'session-title' || purpose === 'compaction') return purpose
      return 'auxiliary'
    }
  })
}
