<script setup>
const props = defineProps({ code: String, result: String })

const words = 'import|as|SELECT|FROM|JOIN|USING|WHERE|GROUP|ORDER|BY|AS|DESC|export'
const pattern = new RegExp(`("""[\\s\\S]*?"""|"[^"]*")|\\b(${words})\\b`, 'g')

function split(text, inString) {
  const parts = []
  let end = 0
  for (const match of text.matchAll(inString ? new RegExp(`()\\b(${words})\\b`, 'g') : pattern)) {
    parts.push({ text: text.slice(end, match.index), kind: inString ? 'string' : '' })
    if (match[1]) parts.push(...split(match[1], true))
    else parts.push({ text: match[0], kind: 'word' })
    end = match.index + match[0].length
  }
  parts.push({ text: text.slice(end), kind: inString ? 'string' : '' })
  return parts
}

const parts = split(props.code, false)
</script>

<template>
  <div class="sample">
    <pre><code><span v-for="(part, i) in parts" :key="i" :class="part.kind">{{ part.text }}</span></code></pre>
    <template v-if="result">
      <p>Result</p>
      <pre><code>{{ result }}</code></pre>
    </template>
  </div>
</template>

<style scoped>
.sample {
  box-sizing: border-box;
  border: 3px solid var(--ink);
  border-radius: var(--drawn);
  padding: clamp(24px, 3vw, 38px) clamp(16px, 3vw, 40px);
  background: var(--white);
  color: var(--ink);
}

pre {
  margin: 0;
  font: 400 clamp(12px, 3.4vw, 17px) / 1.65 var(--code);
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}

code {
  font: inherit;
}

p {
  margin: 18px 0 8px;
  padding-top: 14px;
  border-top: 2px dashed currentcolor;
  font: 400 26px/1 var(--pen);
}

.word {
  color: var(--red);
}

.string {
  color: #80530a;
}

.dark {
  background: var(--ink);
  color: var(--paper);
}

.dark .word,
.dark .string {
  color: #f2bc45;
}
</style>
