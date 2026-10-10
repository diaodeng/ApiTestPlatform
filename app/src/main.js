import {
	createSSRApp
} from "vue";
import App from "./App.vue";
import { setLogContextProvider } from "./utils/logger";
import { findServerByUrl, getServerUrl } from "./utils/storage";

// 日志服务上下文注入：logger 属底层模块不能反向 import storage（循环依赖），
// 这里注册"当前服务条目"回调，日志行内标识与按服务分文件都靠它解析
setLogContextProvider(() => {
	const url = getServerUrl();
	if (!url) return null;
	const entry = findServerByUrl(url);
	return { name: (entry && entry.name) || '', url };
});

export function createApp() {
	const app = createSSRApp(App);
	return {
		app,
	};
}
