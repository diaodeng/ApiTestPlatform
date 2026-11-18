// 处理主题样式
// 说明：主色衍生变量生成后，调用 handleFunctionColors 显式锚定语义功能色，
// 防止历史实现或后续扩展把成功/警告/危险/信息色改写为主色衍生色导致语义混乱。
export function handleThemeStyle(theme) {
	document.documentElement.style.setProperty('--el-color-primary', theme)
	for (let i = 1; i <= 9; i++) {
		document.documentElement.style.setProperty(`--el-color-primary-light-${i}`, `${getLightColor(theme, i / 10)}`)
	}
	for (let i = 1; i <= 9; i++) {
		document.documentElement.style.setProperty(`--el-color-primary-dark-${i}`, `${getDarkColor(theme, i / 10)}`)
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
export function handleDarkMode(enabled) {
	const root = document.documentElement
	if (enabled) {
		root.classList.add('dark')
	} else {
		root.classList.remove('dark')
	}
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
