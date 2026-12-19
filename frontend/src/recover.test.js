import { describe, expect, it } from 'vitest';
import { isChunkLoadError } from './recover.js';

describe('部署后旧 chunk 自恢复识别', () => {
  it('识别浏览器动态 import 失败', () => {
    expect(isChunkLoadError(new Error('Failed to fetch dynamically imported module: /assets/HomeView-old.js'))).toBe(true);
    expect(isChunkLoadError(new Error('Importing a module script failed.'))).toBe(true);
    expect(isChunkLoadError(new Error('Unable to preload CSS for /assets/HomeView-old.css'))).toBe(true);
  });

  it('识别被吞成空模块后由 Vue Router 抛出的组件解析错误', () => {
    expect(isChunkLoadError(new Error('Couldn\'t resolve component "default" at "/"'))).toBe(true);
  });

  it('不把普通业务错误当成 chunk 失效', () => {
    expect(isChunkLoadError(new Error('Request failed with status code 500'))).toBe(false);
  });
});
