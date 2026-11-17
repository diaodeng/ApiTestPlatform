/**
 * FormFieldHelp 气泡浮层（Teleport 实现，独立文件避免组件内混杂 DOM 逻辑）。
 *
 * 职责：把气泡 DOM 挂到 body 下、按锚点定位（上方优先，放不下翻下方）、
 * 屏蔽气泡内部 mousedown（组件的外点关闭监听不会误关）、窗口滚动时关闭。
 * 样式见同目录 formFieldHelpTeleport.css（全局类 form-field-help-popper）。
 */

/** 创建一个气泡浮层，返回 { destroy } */
export function createHelpPopper({ anchorEl, content, placement }) {
  const popper = document.createElement('div');
  popper.className = 'form-field-help-popper';
  popper.textContent = String(content || '');
  document.body.appendChild(popper);

  const arrow = document.createElement('div');
  arrow.className = 'form-field-help-popper__arrow';
  popper.appendChild(arrow);

  const position = () => {
    const rect = anchorEl.getBoundingClientRect();
    const popRect = popper.getBoundingClientRect();
    const margin = 8;
    let left = rect.left + rect.width / 2 - popRect.width / 2;
    left = Math.max(margin, Math.min(left, window.innerWidth - popRect.width - margin));
    let top;
    const wantBottom = placement === 'bottom';
    if (!wantBottom) {
      top = rect.top - popRect.height - 6;
      if (top < margin) {
        // 上方放不下翻转到下方
        popper.classList.add('is-bottom');
        top = rect.bottom + 6;
      }
    } else {
      popper.classList.add('is-bottom');
      top = rect.bottom + 6;
    }
    popper.style.left = `${Math.round(left)}px`;
    popper.style.top = `${Math.round(Math.max(margin, top))}px`;
    // 箭头指向锚点水平中心（限位在气泡内）
    const arrowLeft = Math.min(
      Math.max(12, rect.left + rect.width / 2 - left - 5),
      popRect.width - 20
    );
    arrow.style.left = `${Math.round(arrowLeft)}px`;
  };

  position();

  // 气泡内部点击不冒泡（组件的 document mousedown 外点关闭就不会误关）
  popper.addEventListener('mousedown', event => event.stopPropagation());

  // 滚动/缩放直接关闭（跟随重算成本高，关闭最简单且符合"看完即走"）
  const handleScroll = () => destroy();
  window.addEventListener('scroll', handleScroll, true);
  window.addEventListener('resize', handleScroll);

  let destroyed = false;
  const destroy = () => {
    if (destroyed) return;
    destroyed = true;
    window.removeEventListener('scroll', handleScroll, true);
    window.removeEventListener('resize', handleScroll);
    popper.remove();
  };

  return { destroy };
}
