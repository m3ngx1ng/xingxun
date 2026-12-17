const puppeteer = require('puppeteer-core');
const fs = require('fs');
const path = require('path');

// Execute wappalyzer.js in the current context so the global `wappalyzer` object is available
const wappalyzerCode = fs.readFileSync(path.join(__dirname, 'wappalyzer.js'), 'utf8');
eval(wappalyzerCode);

process.on('unhandledRejection', (reason, promise) => {
    // 仅打印日志，不让进程 crash
});
process.on('uncaughtException', (err) => {
    // 仅打印日志，不让进程 crash
});

// 指纹库（apps.json）与 wappalyzer.js 整个进程只加载一次，所有目标共用
const appsJson = JSON.parse(fs.readFileSync(path.join(__dirname, 'apps.json'), 'utf8'));
wappalyzer.apps = appsJson.apps;
wappalyzer.categories = appsJson.categories;

// 分析单个目标：独立无痕 context（等价旧版"每目标全新浏览器"，无历史状态），
// 失败只影响自己，输出该目标的 JSONL 一行
async function analyzeUrl(browser, url) {
    let context;
    let detectedApps = [];
    let headers = {};
    let error = null;

    if (!url.startsWith('http://') && !url.startsWith('https://')) {
        console.log(JSON.stringify({ url: url, originalUrl: url, applications: [], error: 'invalid protocol' }));
        return;
    }

    try {
        context = await browser.createIncognitoBrowserContext();
        const page = await context.newPage();
        await page.setViewport({ width: 1280, height: 1024 });

        page.on('response', response => {
            // We want the headers from the final main document response
            //（跟随 301/302 后主文档 URL 已变，不能按 URL 字符串比对，
            //  改为取重定向链末端的主导航响应，保证跳转后仍能拿到真实响应头）
            const request = response.request();
            if (request.isNavigationRequest() && request.redirectChain().length === 0) {
                const contentType = response.headers()['content-type'];
                if (response.status() === 200 && contentType && contentType.includes('text/html')) {
                    headers = response.headers();
                }
            }
        });

        try {
            // domcontentloaded：指纹识别只需要 DOM+headers+window 变量，
            // 无需等网络空闲（视频流/轮询/长连接页面 networkidle2 永不满足）
            await page.goto(url, { waitUntil: 'domcontentloaded', timeout: 15000 });
            // 给 JS 一点时间把框架特征挂到 window 上
            await new Promise(resolve => setTimeout(resolve, 3000));
        } catch (e) {
            // timeout is fine, we might still have DOM
        }

        let html = await page.content();

        // Truncate huge HTML to avoid regex explosion in wappalyzer
        if (html.length > 50000) {
            html = html.substring(0, 25000) + html.substring(html.length - 25000, html.length);
        }

        let environmentVars = '';
        try {
            const environmentVarsArray = await page.evaluate(() => {
                return Object.keys(window);
            });
            environmentVars = environmentVarsArray.slice(0, 500).join(' ');
        } catch (e) {
            // 页面导航中 evaluate 抛错时环境变量留空，仍可用 html+headers 分析
        }

        // Setup wappalyzer
        wappalyzer.driver = {
            log: function(args) { },
            displayApps: function() {
                let apps = [];
                for (let app in wappalyzer.detected[url]) {
                    let cats = [];
                    wappalyzer.apps[app].cats.forEach(function(cat) {
                        cats.push(wappalyzer.categories[cat].name);
                    });
                    apps.push({
                        name: app,
                        confidence: wappalyzer.detected[url][app].confidenceTotal.toString(),
                        version: wappalyzer.detected[url][app].version,
                        icon: wappalyzer.apps[app].icon || 'default.svg',
                        website: wappalyzer.apps[app].website,
                        categories: cats
                    });
                }
                this.sendResponse(apps);
            },
            sendResponse: function(apps) {
                detectedApps = apps || [];
            }
        };

        const parsedUrl = new URL(url);
        wappalyzer.analyze(parsedUrl.hostname, url, {
            html: html,
            headers: headers,
            env: environmentVars
        });

    } catch (e) {
        error = e.message || String(e);
    } finally {
        if (context) {
            await context.close().catch(() => {});
        }
    }

    // JSONL：每目标一行，Python 侧逐行解析、逐目标归因成功/失败
    console.log(JSON.stringify({
        url: url,
        originalUrl: url,
        applications: detectedApps,
        error: error
    }));
}

async function main() {
    let file_path = '';
    let single_url = '';

    for (let i = 0; i < process.argv.length; i++) {
        if (process.argv[i].startsWith('--file=')) {
            file_path = process.argv[i].substring(7);
        } else if (process.argv[i].startsWith('--url=')) {
            single_url = process.argv[i].substring(6);
        }
    }

    if (!file_path && !single_url) {
        console.error("Usage: node driver_pptr.js --file=<tasks.json> | --url=<url>");
        process.exit(1);
    }

    // tasks.json: {"concurrency": 3, "targets": ["http://...", ...]}
    let targets = [];
    let concurrency = 3;

    if (file_path) {
        try {
            const data = JSON.parse(fs.readFileSync(file_path, 'utf8'));
            targets = data.targets || [];
            concurrency = data.concurrency || 3;
        } catch (e) {
            process.exit(1);
        }
    } else {
        targets = [single_url];
        concurrency = 1;
    }

    if (targets.length === 0) {
        process.exit(0);
    }

    // 全局看门狗：按并发摊批估算总时长，兜底防进程悬挂
    const globalTimeout = Math.ceil(targets.length / concurrency) * 25000 + 30000;
    const timer = setTimeout(() => {
        process.exit(1);
    }, globalTimeout);
    timer.unref();

    let browser;

    const cleanupAndExit = async () => {
        if (browser) {
            await browser.close().catch(() => {});
        }
        process.exit(0);
    };
    process.on('SIGTERM', cleanupAndExit);
    process.on('SIGINT', cleanupAndExit);

    try {
        browser = await puppeteer.launch({
            executablePath: '/usr/bin/chromium',
            args: ['--no-sandbox', '--disable-setuid-sandbox', '--disable-dev-shm-usage', '--ignore-certificate-errors'],
            ignoreHTTPSErrors: true
        });

        let index = 0;
        const workers = Array(concurrency).fill(null).map(async () => {
            while (index < targets.length) {
                const target = targets[index++];
                await analyzeUrl(browser, target);
            }
        });

        await Promise.allSettled(workers);

    } catch (e) {
        console.error("Browser launch error:", e.message);
        process.exitCode = 1;
    } finally {
        if (browser) {
            await browser.close().catch(() => {});
        }
    }
}

main();
