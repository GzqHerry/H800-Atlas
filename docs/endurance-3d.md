# 永恒号三维封面

星际穿越场景使用 devPilot 的 **Interstellar | Endurance [High Fidelity]** 实体模型，并在设置的「封面场景」内提供作者与 CC BY 4.0 链接。该模型是作者的电影同人模型，不是电影制作方的原始 CG 资产。来源、许可、修改记录和文件散列见 `dist/vendor/endurance-SOURCE.txt`。

动作参考：[Paramount Movies 官方对接片段](https://www.youtube.com/watch?v=v2H1s9gj5DA)。页面不包含电影视频。WebGL 根据三维几何计算透视、前后遮挡、材质和阴影。

## 构图与转轴

`ui/station-3d.ts` 固定透视相机，固定空间站倾角。原模型环形位于 YZ 平面，轴心在原点，沿局部 X 轴旋转，每圈 60 秒。视角从负 X 的对接/引擎侧观察。静态姿态组包裹旋转组，因此轴不随画面转动，不对照片做仿射变形。包围盒逐顶点测量，防止合并网格的保守包围盒造成模型显示过小。

沿用 `h800-station-spin` 偏好；经典与 Liquid Glass 都使用同一原生开关。减少动态效果、后台页面、非工作台页面和封面滚出视口时停止连续绘制。暂停保留当前姿态；重新出现不追赶后台时间。画布像素比 1.5–2、30fps、2048 阴影，模型合并至 10 个材质网格。加载完成的第一帧后才隐藏照片；WebGL 初始化、模型加载或上下文失败均保留静态照片。

`ui/assets/endurance.glb` 是优化后的模型；原始文件约 19.9MB，优化后约 4.6MB，未降低纹理分辨率。模型和 Three.js 解码器打进站内脚本，运行不访问第三方 CDN；仅选中星际穿越且打开工作台时解码和创建 WebGL 场景。当前网关仅提供嵌入式前端，模型随 HTML 传输，这是此次增加的页面体积成本。

## 材质与摄影式照明

参考 [New Deal Studios 制作访谈](https://www.fxguide.com/fxfeatured/real-and-raw-the-miniature-fx-behind-interstellar/) 中固定主光、旋转模型让投影移动的拍摄方法。使用一个略暖的远距离主光，环境与反射补光保持较低强度，取消强蓝色轮廓灯。降低曝光，使用支持的 PCFShadowMap、2048 阴影贴图和较小的 normalBias，减轻悬浮阴影，同时保留可读轮廓。

`ui/station-materials.ts` 沿用作者原来的贴图、面板布局和模型几何；隔热板为低金属度的灰白哑光，金属有独立的金属度和粗糙度，舷窗压低自发光。程序化表面变化附着在模型局部坐标，轻微改变反射率、粗糙度与微表面法线；像素覆盖过小时衰减细颗粒，避免动画闪烁。没有新增逐帧图片或外部纹理请求，也没有改变转轴、构图和旋转周期。

这一处理改善当前同人模型的材质与受光；其几何与原始纹理仍不同于电影的拍摄模型。

## 站点安全策略

保持网关 CSP 不变。meshopt 使用上游纯 JavaScript 参考解码器，只在首次启用时解码，不触发 WebAssembly 编译；纹理通过 GLTFLoader 插件使用 TextureLoader 的图片元素路径，由 `img-src blob:` 允许，不使用 `fetch(blob:)`。浏览器测试响应包含完整生产 CSP，并断言没有策略违规。

## 重建

从来源链接取得原 GLB，校验 SOURCE 中的 SHA256。在 `ui` 执行：

```sh
npm ci
node prepare-station.mjs /path/to/interstellar__endurance_high_fidelity.glb
npm run build
```

`publish.sh` 把 `dist/station-3d.js` 嵌入模板。只修改此封面时保持生产后端不变，按当前生产 HTML 置换前端块并发布增量制品。

## 验证

`python ui/station-smoke.py` 检查实际 GPU 绘制、开关、持久化、减少动态效果、页面隐藏/滚出视口、场景与页面切换、双主题、多尺寸和 WebGL 不可用回退。`python ui/smoke.py` 保留完整主题交互回归。局部转角截图另外检查环形倾角与舱段遮挡。
