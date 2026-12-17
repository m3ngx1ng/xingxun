import MarkdownIt from 'markdown-it';

// 01：关闭原生 HTML，避免模型输出里的标签被当成页面结构执行；
// 02：链接统一新窗口打开并加 rel，防止被同一个标签页劫持。
const markdown = new MarkdownIt({
  html: false,
  linkify: true,
  breaks: true,
  typographer: false
});

const defaultLinkOpen = markdown.renderer.rules.link_open
  || ((tokens, idx, options, env, self) => self.renderToken(tokens, idx, options));

markdown.renderer.rules.link_open = (tokens, idx, options, env, self) => {
  tokens[idx].attrSet('target', '_blank');
  tokens[idx].attrSet('rel', 'noopener noreferrer');
  return defaultLinkOpen(tokens, idx, options, env, self);
};

export function renderMarkdown(content) {
  return markdown.render(String(content || ''));
}

export default renderMarkdown;
