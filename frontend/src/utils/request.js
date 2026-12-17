import axios from 'axios';
import { message } from 'ant-design-vue';


const request = axios.create({
    timeout: 60000,
    withCredentials: true,
});

request.interceptors.request.use(
    (config) => {
        if (config.url && !config.url.startsWith('/api') && !config.url.startsWith('http')) {
            config.url = '/api' + (config.url.startsWith('/') ? config.url : '/' + config.url);
        }
        return config;
    },
    (error) => Promise.reject(error)
);

let isRedirecting = false;

const handleUnauthorized = (config) => {
    if (config?.skipAuthRedirect || config?.url?.includes('/user/login')) {
        return;
    }
    if (isRedirecting) {
        return;
    }

    isRedirecting = true;
    localStorage.removeItem('userInfo');
    message.warning('身份已过期或失效，请重新登录！');
    setTimeout(() => {
        window.location.href = '/login';
    }, 500);
};

request.interceptors.response.use(
    (response) => {
        const res = response.data;
        if (res.code === 401 || res.message === 'not login') {
            handleUnauthorized(response.config);
            if (response.config?.url?.includes('/user/login')) {
                return res;
            }
            return Promise.reject(new Error('未登录或会话已失效'));
        }
        return res;
    },
    (error) => {
        if (error.response?.status === 401) {
            handleUnauthorized(error.config);
            return Promise.reject(new Error('未登录或会话已失效'));
        }
        message.error('网络请求异常，请检查后端服务！');
        return Promise.reject(error);
    }
);

export default request;
