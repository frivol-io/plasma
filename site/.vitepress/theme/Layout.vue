<script setup>
import { useData } from 'vitepress'
import DefaultTheme from 'vitepress/theme-without-fonts'
import HomePage from './HomePage.vue'

const { frontmatter } = useData()
</script>

<template>
  <HomePage v-if="frontmatter.homepage" />
  <DefaultTheme.Layout v-else />
</template>
