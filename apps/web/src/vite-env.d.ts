/// <reference types="vite/client" />

declare const __VITE_DEMO_MODE__: boolean;

interface Window {
  __VITALIS_DEMO_API__?: Record<string, unknown>;
  __VITALIS_DEMO_WEBGPU__?: () => Promise<typeof import('./demo/webgpuEngine')>;
}

declare module '*.glb' {
  const url: string;
  export default url;
}
