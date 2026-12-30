<script setup>
import { onBeforeUnmount, onMounted, ref } from 'vue'
import { withBase } from 'vitepress'
import benchmarks from '../../benchmarks.json'
import CodeSample from './CodeSample.vue'
import { startBottle } from './bottle.js'
import bag from './art/bag.svg'
import book from './art/book.svg'
import cell from './art/cell.svg'
import drop from './art/drop.svg'
import flask from './art/flask.svg'
import tubes from './art/tubes.svg'
import vessel from './art/vessel.svg'

const github = 'https://github.com/frivol-io/plasma'
const charity = 'https://stichtingvoorafweerstoornissen.nl/steun-de-sas-hoe-kun-je-ons-helpen/'

const { source, speed } = benchmarks
const slowest = speed && Math.max(...speed.map((row) => row.seconds))
const factor = speed && (time('Polars') / time('Plasma')).toFixed(1)

function time(name) {
  return speed.find((row) => row.name === name).seconds
}

const sqlSample = `import pandas as pd
import plasma as pm

orders = pd.read_excel("orders.xlsx")

pm.sql("""
    SELECT city, sum(qty) AS total
    FROM orders
    JOIN shops USING (shop)
    GROUP BY city
""", shops="shops.parquet")`

const frameSample = `import plasma as pm

orders = pm.scan_parquet("orders.parquet")
total = pm.sum(pm.col("qty")).alias("total")

(
    orders.filter(pm.col("qty") > 1)
    .group_by(pm.col("city"))
    .agg(total)
    .sort(pm.col("total").desc())
    .collect()
)`

const memorySample = `export PLASMA_MEMORY_LIMIT=8GB
python report.py`

const sections = [
  { title: 'Getting started', text: 'Install Plasma and run a query', art: drop, link: '/getting-started' },
  { title: 'User guide', text: 'SQL, dataframes, memory and threads', art: flask, link: '/user-guide/sql-from-python' },
  { title: 'SQL reference', text: 'Statements, types and functions', art: book, link: '/sql/' },
  { title: 'File formats', text: 'Parquet, Delta Lake, CSV and JSON', art: tubes, link: '/formats/' },
  { title: 'Internals', text: 'How the engine works', art: cell, link: '/internals/' },
]

const hero = ref()
const canvas = ref()
let stop

onMounted(() => {
  stop = startBottle(canvas.value, hero.value)
})
onBeforeUnmount(() => stop?.())
</script>

<template>
  <div class="home">
    <header ref="hero" class="hero">
      <canvas
        ref="canvas"
        role="img"
        aria-label="Ink drawing of a glass bottle of golden plasma, with a blood vessel growing out of it like a plant and red cells for berries"
      ></canvas>
      <div class="wrap">
        <nav aria-label="Main">
          <a :href="withBase('/getting-started')">Docs</a>
          <a :href="github">GitHub</a>
          <a href="#give">Donate</a>
        </nav>
        <div class="title">
          <h1>Plasma</h1>
          <p class="claim">SQL and dataframe<br />engine for Python</p>
          <div class="install">
            <code>pip install blood-plasma</code>
            <span class="pen">not on PyPI yet</span>
          </div>
        </div>
      </div>
    </header>

    <main>
      <img class="vessel" :src="vessel" alt="" />

      <section class="gold">
        <div class="wrap columns flip">
          <div class="words">
            <h2>Query with SQL</h2>
            <p>
              Use the name of a pandas DataFrame or Arrow table as the table name. To query a file, pass its path as a
              keyword argument.
            </p>
            <p><a :href="withBase('/user-guide/sql-from-python')">SQL from Python</a></p>
          </div>
          <CodeSample class="wide dark" :code="sqlSample" />
        </div>
      </section>

      <section class="wrap columns">
        <div class="words">
          <h2>Query with dataframes</h2>
          <p>
            <code>scan_parquet</code> opens a file without loading its rows. Add steps, then call
            <code>collect()</code> to run the query.
          </p>
          <p><a :href="withBase('/user-guide/dataframes')">Dataframes from Python</a></p>
        </div>
        <CodeSample class="wide" :code="frameSample" />
      </section>

      <section class="ink">
        <div class="wrap columns">
          <div class="words">
            <h2>Limit memory</h2>
            <p>
              Set <code>PLASMA_MEMORY_LIMIT</code> before you start Python. Sorts, joins and aggregations that need more
              write temporary files to disk.
            </p>
            <p><a :href="withBase('/user-guide/memory')">Memory</a></p>
          </div>
          <div class="wide words">
            <CodeSample class="light" :code="memorySample" />
            <p class="wider">
              Tested with a 64 MiB limit on 350 MB of Parquet files: all 22 TPC-H queries gave the right answer. The
              whole process used up to 112 MiB.
            </p>
          </div>
        </div>
      </section>

      <section v-if="speed" class="wrap columns">
        <div class="words">
          <p class="number">{{ factor }}×</p>
          <h2>faster than Polars</h2>
          <p>Total time for the 22 TPC-H queries, on the same machine and files.</p>
          <p><a :href="source">How we measured</a></p>
        </div>
        <figure class="wide chart">
          <figcaption>Seconds for all 22 queries</figcaption>
          <div v-for="row in speed" :key="row.name" class="row" :class="{ ours: row.name === 'Plasma' }">
            <span>{{ row.name }}</span>
            <span class="track"><span class="bar" :style="{ width: (100 * row.seconds) / slowest + '%' }"></span></span>
            <span class="pen">{{ row.seconds }}</span>
          </div>
        </figure>
      </section>

      <img class="vessel" :src="vessel" alt="" />

      <section class="wrap cabinet">
        <h2>Documentation</h2>
        <div class="shelf">
          <a v-for="section in sections" :key="section.title" :href="withBase(section.link)">
            <img :src="section.art" alt="" width="120" height="120" loading="lazy" />
            <strong>{{ section.title }}</strong>
            <span>{{ section.text }}</span>
          </a>
        </div>
      </section>

      <section id="give" class="red">
        <div class="wrap give">
          <div class="card">
            <img :src="bag" alt="Drawing of a bag of blood plasma" width="210" height="280" loading="lazy" />
          </div>
          <div class="words">
            <h2>Donate for plasma patients</h2>
            <p>
              Many people with an immune disorder are treated with medicine made from donated blood plasma. The Dutch
              <span lang="nl">Stichting voor Afweerstoornissen</span> supports them and helps research.
            </p>
            <a class="button" :href="charity" target="_blank" rel="noopener">Donate to the foundation</a>
            <span class="pen">Opens their website, in Dutch</span>
          </div>
        </div>
      </section>
    </main>

    <footer class="wrap foot">
      Plasma is written in <a href="https://github.com/anomalyco/blood">Blood</a> and licensed under Apache 2.0. It is
      pre-alpha: the API will change.
    </footer>
  </div>
</template>

<style scoped>
.home {
  background: var(--paper);
  color: var(--ink);
  font: 400 21px/1.5 var(--text);
  overflow: hidden;
}

.wrap {
  box-sizing: border-box;
  max-width: 1248px;
  margin: 0 auto;
  padding: 0 clamp(20px, 5vw, 56px);
}

a {
  color: inherit;
  text-decoration: underline 2px var(--red);
  text-underline-offset: 5px;
}

a:hover {
  color: var(--red);
}

:focus-visible {
  outline: 3px solid var(--red);
  outline-offset: 4px;
}

p {
  margin: 0;
}

h1,
h2,
.number,
.claim {
  font-family: var(--display);
  font-weight: 400;
  margin: 0;
}

h2 {
  font-size: clamp(46px, 5.8vw, 78px);
  line-height: 0.98;
}

.pen {
  font: 400 28px/1.1 var(--pen);
}

.hero {
  position: relative;
  height: 860px;
}

.hero canvas {
  position: absolute;
  inset: 0;
  width: 100%;
  height: 100%;
}

.hero .wrap {
  position: relative;
  height: 100%;
  padding-top: 16px;
  padding-bottom: 76px;
  display: flex;
  flex-direction: column;
  justify-content: space-between;
  pointer-events: none;
}

.hero a,
.hero code {
  pointer-events: auto;
}

nav {
  display: flex;
  gap: 28px;
  font-weight: 700;
}

nav a {
  padding: 10px 0;
}

h1 {
  font-size: clamp(116px, 18.5vw, 252px);
  line-height: 0.8;
  letter-spacing: -0.01em;
  text-shadow: 0.03em 0.025em 0 var(--gold);
}

.claim {
  font-size: clamp(31px, 3.7vw, 48px);
  line-height: 1.02;
  margin: 36px 0 22px;
}

.install {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px 20px;
}

.install code {
  font: 700 19px/1.2 var(--code);
  background: var(--red);
  color: var(--white);
  border: 3px solid var(--ink);
  border-radius: var(--drawn);
  padding: 19px 28px 15px;
}

.vessel {
  display: block;
  width: 100%;
  height: 70px;
  object-fit: cover;
}

.columns {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 48px 72px;
  padding-top: 88px;
  padding-bottom: 88px;
}

.flip > .words {
  order: 1;
}

.words {
  flex: 1 1 320px;
  min-width: 0;
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 24px;
}

.words p {
  max-width: 40ch;
}

.wide {
  flex: 1.35 1 460px;
  min-width: 0;
}

.number {
  font-size: clamp(110px, 14vw, 190px);
  line-height: 0.75;
  color: var(--red);
  white-space: nowrap;
}

.number + h2 {
  font-size: clamp(38px, 4.4vw, 58px);
}

.words .wider {
  max-width: 60ch;
}

.words code {
  font: 400 0.86em/1 var(--code);
}

.light {
  color: var(--ink);
  width: 100%;
}

.gold {
  background: var(--gold);
}

.ink {
  background: var(--ink);
  color: var(--paper);
}

.ink a:hover {
  color: var(--gold);
}

.red {
  background: var(--red);
  color: var(--white);
}

.sample {
  box-sizing: border-box;
  margin: 0;
  border: 3px solid var(--ink);
  border-radius: var(--drawn);
  padding: 38px 40px;
  font: 400 17px/1.65 var(--code);
  background: var(--white);
  overflow-x: auto;
}

.sample :deep(code) {
  font: inherit;
}

.sample :deep(.word) {
  color: var(--red);
}

.sample :deep(.string) {
  color: #80530a;
}

.dark {
  background: var(--ink);
  color: var(--paper);
}

.dark :deep(.word),
.dark :deep(.string) {
  color: #f2bc45;
}

.chart {
  margin: 0;
  box-sizing: border-box;
  background: var(--white);
  border: 3px solid var(--ink);
  border-radius: var(--drawn);
  padding: 32px clamp(20px, 3vw, 40px) 36px;
}

.chart figcaption {
  font-weight: 700;
  margin-bottom: 18px;
}

.row {
  display: grid;
  grid-template-columns: 76px 1fr 60px;
  align-items: center;
  gap: 14px;
  padding: 9px 0;
}

.bar {
  display: block;
  box-sizing: border-box;
  height: 34px;
  background: #dcc9a2;
  border: 3px solid var(--ink);
  border-radius: var(--drawn);
}

.ours {
  font-weight: 700;
}

.ours .bar {
  background: var(--red);
}

.cabinet {
  padding-top: 80px;
  padding-bottom: 80px;
  text-align: center;
}

.shelf {
  display: flex;
  flex-wrap: wrap;
  gap: 44px 24px;
  margin-top: 52px;
}

.shelf a {
  flex: 1 1 180px;
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 14px;
  text-decoration: none;
}

.shelf strong {
  font: 400 33px/1 var(--display);
}

.shelf span {
  font-size: 18px;
  line-height: 1.35;
  max-width: 20ch;
}

.give {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: center;
  gap: 44px 88px;
  padding-top: 80px;
  padding-bottom: 80px;
}

.give .words {
  flex: 0 1 600px;
}

.give .words p {
  max-width: 44ch;
}

.card {
  background: var(--paper);
  border: 3px solid var(--ink);
  border-radius: var(--drawn);
  padding: 30px 44px;
  transform: rotate(-2deg);
}

.button {
  font: 400 32px/1 var(--display);
  background: var(--gold);
  color: var(--ink);
  border: 3px solid var(--ink);
  border-radius: var(--drawn);
  padding: 18px 34px 16px;
  text-decoration: none;
}

.foot {
  padding-top: 28px;
  padding-bottom: 40px;
}
</style>
