// 每个配置键的中文解释（新增键时记得一起补）
const KEY_INFO = {
  data_path:       '语料目录，相对工程根。按问题或正文分组留出验证样本',
  data_format:     'auto 自动识别，txt 按正文读取，jsonl 按行解析 JSON',
  q_field:         '问答语料的问题字段，与 a_field 成对填写，留空自动识别',
  a_field:         '问答语料的回答字段，与 q_field 成对填写，留空自动识别',
  prompt:          '最后一步的采样预览提示，留空自动选择',
  model:           '模型名，权重存到标准目录 model/<名字>/（config.json + model.safetensors）',
  cache_dir:       '切词缓存根目录，缓存保存在 training/<指纹> 下，默认由缓存管理页统计',
  chat_mode:       'true = 按模型的对话模板生成，false = 纯文本续写',
  chat_temperature: '采样温度，越大越随机，越小越保守',
  chat_top_k:      '每个字只从概率最高的 K 个里采样，0 = 不截断',
  chat_repeat_penalty: '仅惩罚最近生成的 64 个字中已出现的字符，1 关闭，建议从 1.05 试起',
  chat_max_new:    '生成 token 上限，包含可选的思考和结构标记，遇到结束符提前停止',
  n_layer:         'Transformer 层数，增加层数会增加计算量和参数量',
  n_head:          '注意力头数，必须能整除 n_embd',
  n_embd:          '隐藏维度，决定模型宽度',
  block_size:      '上下文长度，一次最多能看多少个字',
  batch_size:      '每步并行多少段，显存不够就调小',
  qa_ratio_start:  '混合语料起始问答批次比例，0 到 1。单一语料自动使用全部可用样本',
  qa_ratio_end:    '混合语料末期问答批次比例，0 到 1',
  qa_ramp_start:   '从此进度开始调整问答比例，剩余步数的一半用于过渡。范围 [0, 1)',
  qa_focus_kinds:  '优先问答的 JSONL kind，英文逗号分隔，留空则统一采样',
  qa_focus_ratio:  '优先类型占问答批次和问答验证指标的权重，取 0 到 1 之间的值',
  max_iters:       '参数更新总步数，每步最多处理 batch_size × block_size × grad_accum 个位置',
  eval_interval:   '每多少步验证一次，最后一步也验证。有问答时按回答损失选择最佳模型',
  eval_iters:      '每个集合的固定评估批数预算。问答按组分配，正文对照和错配对照另计',
  lr:              '学习率，太大发散、太小收敛慢',
  weight_decay:    '权重衰减，正则化用',
  grad_clip:       '梯度裁剪阈值，防止梯度爆炸',
  dropout:         '随机丢弃比例，数据少时调大防止过拟合',
  seed:            '随机种子，固定后结果可复现',
  grad_accum:      '每次更新前累积多少个微批，按有效目标数加权。显存紧张时可减小 batch_size 并增大此值',
  warmup_iters:    '学习率线性预热的步数',
  lr_decay:        '学习率衰减方式：cosine 余弦退火 / none 恒定',
  min_lr_frac:     '退火终点 = 初始学习率 × 这个比例',
  grad_checkpoint: '梯度检查点，省显存但慢 20~30%',
  save_every:      '0 = 只存最优；>0 = 额外每 N 步强制存档（防止长时间无提升时中断白跑）',
  keep_best_checkpoints: '保留最近 N 个“验证变好”的 checkpoint；0 = 不保留，-1 = 不限制',
  keep_forced_checkpoints: '保留最近 N 个强制保存的 checkpoint；0 = 不保留，-1 = 不限制',
  save_dtype:      '根目录推理权重精度，完整断点始终保留训练精度',
  max_vocab:       '词表总上限，含问答的 6 个专用标记。0 表示最多 65,536 个',
  val_frac:        '按问题或正文分组留出的比例，取 0 到 1 之间的值。同题不同答案不会跨组',
};

const FT_KEY_INFO = {
  source: 'hf 读取本地模型目录，ollama 读取已下载的模型或 GGUF',
  base_model: 'HF 目录、Ollama 模型名或本地 GGUF 路径',
  data_path: '语料目录或单个 TXT、JSON、JSONL、NDJSON 文件',
  output_name: '保存到 model/finetune/<名称>/，不能与现有目录同名',
  method: 'lora 只更新适配器，full 更新全部参数',
  export: 'merged 导出完整模型，adapter 只保存 LoRA 适配器',
  epochs: '遍历语料的轮次',
  max_steps: '累计优化步数上限，0 表示仅按轮次结束',
  learning_rate: 'AdamW 学习率',
  max_length: '单条训练序列的 token 数上限',
  lora_rank: '低秩矩阵的秩',
  lora_alpha: 'LoRA 缩放系数',
  lora_dropout: 'LoRA 丢弃率，范围为 0 到 1（不含 1）',
  lora_targets: 'all-linear 或英文逗号分隔的模块名',
  device: 'auto / cpu / cuda',
  precision: 'auto / fp32 / bf16 / fp16',
};
function cfgItems() {
  return $('#cfgKind').value === 'finetune' ? FT_CONFIGS : CONFIGS;
}
let cfgBaseline = null;
function refreshCfgPicker(name) {
  setConfigOptions($('#cfgSelect'), cfgItems(), name);
  renderCfgForm();
}
function syncTrainPicker(name) {
  if ($('#cfgKind').value !== 'train') return;
  const form = $('#cfgForm');
  const edited = [...form.querySelectorAll('[data-k]')].some(el => el.value !== cfgBaseline?.[el.dataset.k]);
  if (!edited) {
    refreshCfgPicker(name);
    $('#cfgState').textContent = '';
  } else {
    setConfigOptions($('#cfgSelect'), CONFIGS);
    if ($('#cfgSelect').value === name) $('#cfgState').textContent = '配置页保留了未保存的修改';
  }
}
function renderCfgForm() {
  const c = cfgItems().find(x => x.name === $('#cfgSelect').value);
  const form = $('#cfgForm');
  form.replaceChildren();
  cfgBaseline = c?.props;
  $('#btnCfgSave').disabled = !c;
  if (!c) {
    form.textContent = '该目录暂无配置文件';
    return;
  }
  const isFt = $('#cfgKind').value === 'finetune';
  const values = isFt ? {...FT_DEFAULTS, ...c.props} : c.props;
  for (const [k, val] of Object.entries(values)) {
    const row = document.createElement('div');
    row.className = 'cfgrow';
    row.innerHTML = '<div class="cfgmeta"><div class="k"></div><div class="d"></div></div><div class="ctl"></div>';
    row.querySelector('.k').textContent = k;
    row.querySelector('.d').textContent = (isFt && FT_KEY_INFO[k]) || KEY_INFO[k] || '';
    const value = String(val);
    const flag = value === 'true' || value === 'false';
    const ctl = document.createElement(flag ? 'select' : 'input');
    if (flag) ctl.append(new Option('true'), new Option('false'));
    else ctl.type = 'text';
    ctl.dataset.k = k;
    ctl.value = value;
    row.querySelector('.ctl').appendChild(ctl);
    form.appendChild(row);
  }
}
$('#cfgKind').onchange = () => {
  $('#cfgState').textContent = '';
  refreshCfgPicker();
};
$('#cfgSelect').onchange = () => {
  $('#cfgState').textContent = '';
  renderCfgForm();
};
$('#btnCfgSave').onclick = async () => {
  const name = $('#cfgSelect').value, kind = $('#cfgKind').value;
  const updates = {};
  document.querySelectorAll('#cfgForm [data-k]').forEach(el => updates[el.dataset.k] = el.value);
  const r = await api('config/save', {method:'POST', headers:{'Content-Type':'application/json'},
                                      body: JSON.stringify({name, kind, updates,
                                        expected:kind === 'train' ? cfgBaseline : undefined})});
  $('#cfgState').textContent = r.ok ? '已保存，修改 ' + r.changed.length + ' 项，新增 ' + r.added.length + ' 项'
                                    : ('失败：' + r.error);
  if (!r.ok) return;
  if (kind === 'finetune') {
    await loadFineTuneConfigs();
    FineTune.configUpdated(name);
    if ($('#cfgKind').value === kind) refreshCfgPicker();
  } else {
    await loadTrainConfigs();
    Training.configUpdated(name);
    if ($('#cfgKind').value === kind) refreshCfgPicker();
    await loadChatConfigs();
  }
};

let MODELS = [];                    // /api/models 的缓存（签名页用）
async function loadModels() {
  const r = await api('models');
  MODELS = r.models || [];
}
