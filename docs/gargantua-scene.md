# 卡冈图雅黑洞封面

设置 → 封面场景提供独立的 `gargantua` 选项，与月球基地、火星雪原、永恒号并列。原 `interstellar` 值及所有既有选择保持有效，显示名改为永恒号以区分两个星际穿越场景。吸积盘流动使用独立的 `h800-black-hole-motion` 偏好，不改变空间站旋转或天气设置。经典与 Liquid Glass 都使用同一个原生设置源。

## 视觉与实现

`ui/black-hole.ts` 在三维空间内对视线做有界的 Schwarzschild 近似积分，追踪与薄吸积盘的交点，形成中央阴影、前景横向盘面、上下引力透镜光弧。程序化辐射纹理按不同半径的角速度移动，最后由 HDR 亮部生成克制的辉光。固定约 23° 的倾斜镜头，放大至光弧和盘面出框的近景；内侧物质约 18 秒一圈，外侧按半径减速，不旋转截图，也不引入电影视频或外部模型。

这是服务于网页的电影风格近似，并非 DNEG 的 Kerr/DNGR 渲染器或科研模拟。参考：

- [DNEG 首席科学家在 CERN Courier 的制作说明](https://cerncourier.com/a/building-gargantua/)
- [EHT 对电影中薄盘、亮度与对称性艺术选择的说明](https://eventhorizontelescope.org/faq/how-realistic-are-movie-depictions-black-holes-eg-interstellar)

保留前两次盘面穿越，过滤临界曲线附近不可分辨的高阶细节。前景盘面不受该过滤影响，始终能够横穿黑洞剪影。盘面细纹按屏幕像素覆盖做衰减，降低细小亮点和动态闪烁。

## 生命周期与开销

作为 `station-3d.ts` 的独立模块打包，复用现有 Three.js 依赖；无额外网络请求或 WASM；静态预览帧随本地脚本嵌入。只有选择黑洞并进入工作台才创建渲染器。两次绘制（光线积分/HDR 合成），最高 24fps，内部图像不超过 1152×480。后台、非工作台、滚出视口、暂停或系统减少动态效果时停止连续绘制；返回不追赶时间。调整尺寸只改变分辨率和视场比例。

WebGL/HDR/着色器不可用或上下文丢失时，保留与动态场景同构图的渲染截帧；设置说明同步切换。`ui/assets/gargantua-preview.webp` 同时用于设置卡片与静态回退，由项目自己的实时画布导出，不依赖第三方素材。保留生产 CSP。此处不修改网关、作业服务或已选中的用户场景。

## 验证

- `python ui/black-hole-smoke.py`：实际 GPU 绘制和图像流动、斜向盘面、光弧出框、中央阴影、暂停持久化、双主题、三种宽度、后台/离屏/页面切换暂停、CSP、静态回退。
- `python ui/station-smoke.py`：永恒号保持原有旋转与生命周期。
- `python ui/smoke.py`：Liquid Glass 主题和设置交互回归。

人工检查 1440、820、390px 布局，以及实际线上封面与设置。

## 更新预览截帧

在 `ui` 运行 `python black-hole-smoke.py --capture-preview`，由实际画布导出预览；之后执行 `npm run build`。预览、静态回退与实时画面共享同一镜头构图。手机保留近景裁切，并在上沿渐隐，避免在标题下出现生硬的横向接缝。

本次近景构图另参考了 [电影画面的报道示例](https://www.slashfilm.com/583553/interstellar-ending-explained-join-us-in-the-space-library-as-we-ask-does-it-hold-up/)；未把电影画面直接贴进页面。
