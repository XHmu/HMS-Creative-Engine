import {defineConfig} from 'vite';import react from '@vitejs/plugin-react';import {readFileSync} from 'node:fs';import {dirname, resolve} from 'node:path';import {fileURLToPath} from 'node:url';
// 前端构建版本与后端运行版本读取同一份仓库根 VERSION 文件，不维护第二套版本号。
const buildVersion = readFileSync(resolve(dirname(fileURLToPath(import.meta.url)), '..', 'VERSION'), 'utf8').trim();
export default defineConfig({plugins:[react()],define:{__APP_BUILD_VERSION__:JSON.stringify(buildVersion)}});
