<template>
  <a-config-provider :theme="theme">
    <router-view></router-view>
  </a-config-provider>
</template>

<script setup>
const theme = {
  token: {
    colorPrimary: '#0f766e',
    colorInfo: '#0f766e',
    colorText: '#172033',
    colorTextSecondary: '#64748b',
    colorBorder: '#e2e8f0',
    borderRadius: 8,
    fontFamily: '-apple-system, BlinkMacSystemFont, "Segoe UI", "PingFang SC", "Hiragino Sans GB", "Microsoft YaHei", sans-serif',
  },
};
</script>

<style>
html, body {
  margin: 0;
  padding: 0;
  width: 100%;
  height: 100%;
  background-color: var(--xx-bg);
}

#app {
  width: 100%;
  height: 100%;
  max-width: none !important;
  padding: 0 !important;
}
</style>
