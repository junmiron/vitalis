import { copyFileSync } from 'node:fs';

copyFileSync(new URL('../dist-demo/demo.html', import.meta.url), new URL('../dist-demo/index.html', import.meta.url));
