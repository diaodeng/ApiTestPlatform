// 处理主题样式
// 说明：主色衍生变量生成后，调用 handleFunctionColors 显式锚定语义功能色，
// 防止历史实现或后续扩展把成功/警告/危险/信息色改写为主色衍生色导致语义混乱。
//
// 关键：light-N 的语义在浅色/暗色两套模式下相反——
//   浅色（EP 默认）：light-N 越大越"浅亮"（向白靠拢），light-3 常用于按钮悬停；
//   暗色（dark/css-vars.css）：light-N 越大越"暗沉"（向背景靠拢），
//     例：默认蓝 light-3=rgb(51,117,185) 比主色 #409eff 暗，light-9 几乎等于背景色。
// 因此本方法按当前是否处于暗色模式选择生成方向：浅色向白混合，暗色向黑混合，
// 保证所有引用 light-N/dark-N 的组件（按钮、标签、菜单激活态等）在两种模式下都符合 EP 官方观感。
export function handleThemeStyle(theme) {
	const isDark = document.documentElement.classList.contains('dark')
	document.documentElement.style.setProperty('--el-color-primary', theme)
	for (let i = 1; i <= 9; i++) {
		if (isDark) {
			// 暗色语义：light-N 向黑混合（对应官方 dark 变量表方向），
			// dark-N 反而是"提亮色"（对应官方 dark-2=更亮的悬停色），向白混合
			document.documentElement.style.setProperty(`--el-color-primary-light-${i}`, `${getDarkColor(theme, i / 10)}`)
			document.documentElement.style.setProperty(`--el-color-primary-dark-${i}`, `${getLightColor(theme, i / 10)}`)
		} else {
			document.documentElement.style.setProperty(`--el-color-primary-light-${i}`, `${getLightColor(theme, i / 10)}`)
			document.documentElement.style.setProperty(`--el-color-primary-dark-${i}`, `${getDarkColor(theme, i / 10)}`)
		}
	}
	handleFunctionColors()
}

// 锚定语义功能色：成功/警告/危险/信息是语义色，不跟随主题色变化，保持 Element Plus 默认值。
// 预留扩展点：若未来需要"功能色跟随主题"策略，可在此方法内按主色 hue 计算生成。
export function handleFunctionColors() {
	const defaults = {
		'--el-color-success': '#67C23A',
		'--el-color-warning': '#E6A23C',
		'--el-color-danger': '#F56C6C',
		'--el-color-error': '#F56C6C',
		'--el-color-info': '#909399'
	}
	Object.entries(defaults).forEach(([key, value]) => {
		document.documentElement.style.setProperty(key, value)
	})
}

// 切换暗色模式
// 实现方式：Element Plus 官方暗色主题通过 html.dark class 生效（暗色变量表在 dark/css-vars.css 中定义），
// 此处只负责 class 的挂载与移除；持久化由 settings store 的 darkMode 字段承担。
// 注意：class 挂载后必须重新生成主题衍生变量——handleThemeStyle 依赖 html.dark
// 判断 light-N 的生成方向（浅色向白混/暗色向黑混），否则暗色下衍生色仍是浅色语义（泛白）。
export function handleDarkMode(enabled) {
	const root = document.documentElement
	if (enabled) {
		root.classList.add('dark')
	} else {
		root.classList.remove('dark')
	}
	// settingsStore 未在本模块引入，直接读 localStorage 的主题色（与 store 同源）
	const storage = JSON.parse(localStorage.getItem('layout-setting')) || {}
	handleThemeStyle(storage.theme || '#409EFF')
}

// hex颜色转rgb颜色
export function hexToRgb(str) {
	str = str.replace('#', '')
	let hexs = str.match(/../g)
	for (let i = 0; i < 3; i++) {
		hexs[i] = parseInt(hexs[i], 16)
	}
	return hexs
}

// rgb颜色转Hex颜色
export function rgbToHex(r, g, b) {
	let hexs = [r.toString(16), g.toString(16), b.toString(16)]
	for (let i = 0; i < 3; i++) {
		if (hexs[i].length == 1) {
			hexs[i] = `0${hexs[i]}`
		}
	}
	return `#${hexs.join('')}`
}

// 变浅颜色值
export function getLightColor(color, level) {
	let rgb = hexToRgb(color)
	for (let i = 0; i < 3; i++) {
		rgb[i] = Math.floor((255 - rgb[i]) * level + rgb[i])
	}
	return rgbToHex(rgb[0], rgb[1], rgb[2])
}

// 变深颜色值
export function getDarkColor(color, level) {
	let rgb = hexToRgb(color)
	for (let i = 0; i < 3; i++) {
		rgb[i] = Math.floor(rgb[i] * (1 - level))
	}
	return rgbToHex(rgb[0], rgb[1], rgb[2])
}
