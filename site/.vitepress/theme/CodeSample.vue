<script setup>
const props = defineProps({ code: String })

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
  <pre
    class="sample"
    tabindex="0"
  ><code><span v-for="(part, i) in parts" :key="i" :class="part.kind">{{ part.text }}</span></code></pre>
</template>
