# ECharts 配置模板

SKILL.md 规定可视化**只允许用 ECharts**（唯一被 `--validate-html` 全面
校验的库）。这份文件给一些常见图表类型的最小可工作 option 片段，省去
查 API 的时间。

> **画什么图（柱/线/饼/双轴...）由你（模型）自己判断**——本文不做图表选型
> 建议，只给"假设你选了 X 图，对应的 ECharts option 大致长这样"的代码参考。

---

## 折线图（趋势）
```javascript
{
  tooltip: { trigger: 'axis' },
  legend: { bottom: 0 },
  grid: { left: '3%', right: '4%', bottom: '12%', containLabel: true },
  xAxis: { type: 'category', data: ['1月','2月','3月'] },
  yAxis: { type: 'value', name: '<度量名>' },
  series: [{
    name: '<系列名>', type: 'line', smooth: true,
    data: [820, 932, 901],
    itemStyle: { color: '#667eea' },
    areaStyle: { color: 'rgba(102,126,234,0.1)' }
  }]
}
```

## 柱状图（分类对比）
```javascript
{
  tooltip: { trigger: 'axis' },
  grid: { left: '3%', right: '4%', bottom: '8%', containLabel: true },
  xAxis: { type: 'category', data: ['<类别1>','<类别2>','<类别3>'] },
  yAxis: { type: 'value', name: '<度量名>' },
  series: [{
    type: 'bar', data: [1523, 1089, 876],
    barWidth: '50%',
    label: { show: true, position: 'top' }
  }]
}
```

## 饼图 / 环形图（占比）
```javascript
{
  tooltip: { trigger: 'item', formatter: '{b}: {c} ({d}%)' },
  legend: { bottom: 0, type: 'scroll' },
  series: [{
    type: 'pie',
    radius: ['40%', '70%'],   // 环形图；改 ['0%', '70%'] 为实心
    center: ['50%', '45%'],
    data: [
      { value: 1523, name: '<类别1>' },
      { value: 1089, name: '<类别2>' },
      { value: 876,  name: '<类别3>' }
    ]
  }]
}
```

## 双轴组合图（量 + 率）
```javascript
{
  tooltip: { trigger: 'axis' },
  legend: { bottom: 0 },
  xAxis: { type: 'category', data: ['Q1','Q2','Q3','Q4'] },
  yAxis: [
    { type: 'value', name: '<左轴度量>', position: 'left' },
    { type: 'value', name: '<右轴度量>', position: 'right',
      axisLabel: { formatter: '{value}%' } }
  ],
  series: [
    { name: '<左轴系列>', type: 'bar',  yAxisIndex: 0, data: [2300, 2800, 3100, 3500] },
    { name: '<右轴系列>', type: 'line', yAxisIndex: 1, data: [12, 21.7, 10.7, 12.9] }
  ]
}
```

## 横向条形图（Top N）
```javascript
{
  tooltip: { trigger: 'axis', axisPointer: { type: 'shadow' } },
  grid: { left: '20%', right: '8%', bottom: '4%', containLabel: true },
  xAxis: { type: 'value' },
  yAxis: { type: 'category', data: ['E','D','C','B','A'], inverse: true },
  series: [{
    type: 'bar', data: [234, 456, 678, 890, 1234],
    label: { show: true, position: 'right' }
  }]
}
```

---

**使用提示**：直接把上面任一片段嵌入 HTML：

```html
<div id="chart1" style="width:100%; height:400px;"></div>
<!--__ECHARTS_INLINE__-->
<script>
  const opt = { /* 上面任一 option */ };
  echarts.init(document.getElementById('chart1')).setOption(opt);
</script>
```

`<!--__ECHARTS_INLINE__-->` 是 ECharts 内联占位符（必须恰好一个，放在 `<head>` 或任何 `echarts.init` 之前），由下一步的 `--embed-echarts` 替换为本地 vendor 库；**禁止**把它改成任何 CDN/外链形式。

## ⚠️ ECharts 离线内联（禁止 CDN）

报告要在离线/内网双击可开，**ECharts 一律本地 vendor + 内联，禁止任何 CDN/外链 `<script src>` 加载**：

- vendor 资产（本技能自带，固定版本，勿手改）：`assets/echarts.min.js`（ECharts 5.5.0 原样字节，来自官方 npm 包）、`assets/echarts-5.5.0.LICENSE.txt`（Apache License 2.0 全文）、`assets/echarts-5.5.0.json`（版本/来源 URL/sha256/字节数 metadata）。
- 写 HTML 时在 `<head>` 放占位符 `<!--__ECHARTS_INLINE__-->`。
- 生成后运行内联（离线执行，自动校验 vendor sha256，原子写，幂等）：

```bash
python "${SKILL_DIR}/scripts/html_report.py" --embed-echarts <output.html>
```

- 内联产物是带许可证/来源/sha256 注释的 `<script data-echarts-inline="5.5.0">…</script>` 块。**不要**手贴库字节、**不要**写 CDN 标签、**不要**留占位符不替换 —— 三者都会被 `--validate-html` 拒绝。

## validate-html 会校验（ECharts 相关）
- 使用 `echarts.*` 时必须存在且仅存在一个完整、sha 匹配的 `data-echarts-inline` vendor 块，且位于首个 `echarts.init` 之前
- 外部 CDN/外链 `<script src>` 形式的 ECharts、`<!--__ECHARTS_INLINE__-->` 占位残留、截断/篡改/伪造的 vendor 块 → 报错
- `init(document.getElementById('chart1'))` 的 `'chart1'` 在 HTML 中确实存在
- option 中数据值不能含裸 `NaN` / `Infinity`（用 `null` 或具体数字代替）
