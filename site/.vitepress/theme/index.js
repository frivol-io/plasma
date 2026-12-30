import '@fontsource/rakkas/latin-400.css'
import '@fontsource/alegreya/latin-400.css'
import '@fontsource/alegreya/latin-400-italic.css'
import '@fontsource/alegreya/latin-700.css'
import '@fontsource/courier-prime/latin-400.css'
import '@fontsource/courier-prime/latin-700.css'
import '@fontsource/nanum-pen-script/latin-400.css'
import DefaultTheme from 'vitepress/theme-without-fonts'
import Layout from './Layout.vue'
import './docs.css'

export default { extends: DefaultTheme, Layout }
