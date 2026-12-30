import { readFileSync } from 'node:fs'

const { source, speed } = JSON.parse(readFileSync(new URL('benchmarks.json', import.meta.url)))
if (speed) {
  const time = (name) => speed.find((row) => row.name === name)?.seconds
  if (!source) {
    stop('has times but no "source". Link the page that says how they were measured')
  }
  if (!(time('Plasma') > 0 && time('Polars') > 0)) {
    stop('needs a time in "seconds" for both Plasma and Polars')
  }
  if (time('Polars') / time('Plasma') < 1.05) {
    stop('says that Plasma is not faster than Polars, but the homepage would claim it is. Set "speed" to null')
  }
}

function stop(problem) {
  console.error(`site/benchmarks.json ${problem}.`)
  process.exit(1)
}
