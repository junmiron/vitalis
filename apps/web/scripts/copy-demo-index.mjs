import { copyFileSync } from 'node:fs';

copyFileSync(new URL('../dist/demo.html', import.meta.url), new URL('../dist/index.html', import.meta.url));
