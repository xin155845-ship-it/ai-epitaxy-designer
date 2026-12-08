# 材料与接口来源核验

核验日期：2026-10-27。首版采用少量可追溯事实参数，所列网页和文献的核验范围分别标注。

1. Ioffe NSM Archive, AlGaAs, Band structure and carrier concentration：
   https://www.ioffe.ru/SVA/NSM/Semicond/AlGaAs/bandstr.html
   实际读取300K带隙线性近似、GaAs/AlGaAs材料对带阶。采用Eg=1.424+1.247x及ΔEc=0.79x，派生Ev保持局部带隙一致。网页中的其他Γ能隙插值、温度式与交叉点信息未混入本版模型。ΔEv=-0.46x的舍入差单独记录。
2. Ioffe NSM Archive, AlGaAs, Basic Parameters at 300K：
   https://www.ioffe.ru/SVA/NSM/Semicond/AlGaAs/basic.html
   实际读取电子质量、空穴标量质量、晶格常数和静态介电常数。HH各向异性和方向性没有从此网页得到验证，故HH模块标实验性。
3. SciPy eigh_tridiagonal官方接口：
   https://docs.scipy.org/doc/scipy/reference/generated/scipy.linalg.eigh_tridiagonal.html
   核验select='i'与select_range；实际环境SciPy1.18.1，测试使用真实函数。
4. OpenAI官方Images and vision / Responses API文档：
   https://developers.openai.com/api/docs/guides/images-vision
   https://developers.openai.com/api/reference/resources/responses/methods/create
   实现input_image、data URL和结构化输出格式；没有调用真实付费服务，模型权限/真实准确性尚未验收。
5. FastAPI/Pydantic官方接口作为实现约定：
   https://fastapi.tiangolo.com/
   https://docs.pydantic.dev/latest/
   实际安装版本和调用已通过API测试，未照搬完整云端模板。
6. 界面风格参考开源软件WinMerge。

## 尚未验证的文献入口

Vurgaftman等2001、2003论文仅作为后续参数扩展入口，本次未核验其全文、勘误及后续修订，材料库未假称采用其完整推荐表。NSM网页核验不等于原始论文及勘误穷尽审查。后续应核验原文、方向有效质量和实验标定，再提升模型等级。

材料数值采用显式受限函数，不执行JSON中的任意表达式。来源版本、范围、单位、未知不确定度和状态进入材料库与计算结果；对0.003x eV的舍入调整在报告中说明。


## 0.4.0自洽与界面方法 2026年10月28日

- QTCAD自洽理论：https://docs.nanoacademic.com/qtcad/theory_spin_fem/schrodinger_poisson/ ，用于子带占据、FD统计与电荷反作用。
- QTCAD电静力学：https://docs.nanoacademic.com/qtcad/theory_spin_fem/poisson/ ，用于电荷、电势和边界符号。未照搬其商业代码。
- QTCAD背景电荷：https://docs.nanoacademic.com/qtcad/tutorials/device/background_charges/ ，用于面电荷与体电荷的区分。
- nextnano界面宽度：https://www.nextnano.com/docu/nextnano.NEGF/reference/keywords/Structure/InterfaceWidth.html ，用于Gaussian核FWHM的明确约定。
- nextnano公开GaAs自洽对照：https://www.nextnano.com/docu/nextnanoplus/latest/validation/transistor_GaAs_schroedinger_poisson_selfconsistency_Greg_Snider.html 。本版本未声称已复现其完整结构及数值；先用独立解析电静力学和盒谱/占据基准验证内核。

材料参数值未改变。新增示例ND、界面电荷和过渡宽度均为明确的计算演示假设，不是从用户实验推定或某材料的默认真实参数。本次采用公开官方文档方法说明，未新增实际阅读全文的学术论文。

应用图标通过OpenAI Image原创生成及定向编辑，PNG透明；ICO多分辨率只作文件格式封装。图形不包含实验数据或外部软件品牌素材。
