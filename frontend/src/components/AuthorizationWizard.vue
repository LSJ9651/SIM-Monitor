<template>
  <el-dialog
    :model-value="modelValue"
    :title="mode === 'reauth' ? '重新授权手机号' : '添加中国电信手机号'"
    width="680px"
    class="auth-wizard-dialog"
    :close-on-click-modal="false"
    :close-on-press-escape="!busy"
    :show-close="!busy"
    destroy-on-close
    @update:model-value="onVisibleChange"
    @closed="onClosed"
  >
    <div class="wizard-steps">
      <el-steps :active="step" finish-status="success" align-center>
        <el-step title="手机号" />
        <el-step title="滑块验证" />
        <el-step title="短信验证码" />
        <el-step title="服务密码" />
      </el-steps>
    </div>

    <el-alert v-if="errorMessage" :title="errorMessage" type="error" show-icon :closable="false" style="margin-bottom: 14px" />
    <div v-if="infoMessage" class="notice-strip" style="margin-bottom: 14px">{{ infoMessage }}</div>

    <section v-if="step === 0">
      <el-form label-position="top" @submit.prevent="requestChallenge">
        <el-form-item label="中国电信手机号">
          <el-input
            v-model="phone"
            :disabled="mode === 'reauth'"
            maxlength="11"
            inputmode="numeric"
            placeholder="请输入 11 位手机号"
            autocomplete="off"
          />
        </el-form-item>
        <el-form-item label="账户备注（可选）">
          <el-input v-model="note" maxlength="100" placeholder="例如：主卡、备用卡、家人卡" />
        </el-form-item>
      </el-form>
      <div class="notice-strip">
        下一步需要获取中国电信官方滑块验证图片。整个授权过程中不会在页面显示 DeviceId、Token 或服务密码。
      </div>
      <div class="wizard-actions">
        <el-button :disabled="loading" @click="closeDialog">取消</el-button>
        <el-button type="primary" :loading="loading" @click="requestChallenge">获取滑块</el-button>
      </div>
    </section>

    <section v-else-if="step === 1">
      <div v-if="challenge" class="slider-stage">
        <img ref="backgroundImg" class="background" :src="backgroundSrc" alt="滑块背景" />
        <img ref="pieceImg" class="piece" :src="pieceSrc" alt="" />
      </div>
      <div class="slider-control">
        <input
          v-model.number="sliderValue"
          type="range"
          min="0"
          :max="sliderMax || 100"
          step="0.1"
          :disabled="!sliderReady || smsSent || loading"
          @pointerdown="beginDrag"
          @keydown="beginDrag"
          @input="onSliderInput"
        />
        <div class="toolbar" style="justify-content: space-between">
          <span class="muted" style="font-size: 12px">
            {{ smsSent ? '短信已发送，请勿重复请求。' : '请手动拖动滑块到缺口位置。' }}
          </span>
          <div class="toolbar">
            <el-button size="small" :disabled="loading || smsSent" @click="refreshChallenge">刷新滑块</el-button>
            <el-button size="small" type="primary" :loading="sending" :disabled="!sendReady || smsSent || loading" @click="sendSms">
              发送短信
            </el-button>
          </div>
        </div>
      </div>
      <div class="warning-strip" style="margin-top: 14px">
        滑块验证和短信发送由电信官方接口完成。同一授权会话只能发送一次短信，请确认收到验证码后再继续。
      </div>
      <div class="wizard-actions">
        <el-button :disabled="loading || sending" @click="closeDialog">取消授权</el-button>
        <el-button v-if="smsSent" type="primary" :disabled="loading" @click="step = 2">已收到短信，下一步</el-button>
      </div>
    </section>

    <section v-else-if="step === 2">
      <el-form label-position="top" @submit.prevent="verifySms">
        <el-form-item label="六位短信验证码">
          <el-input
            v-model="smsCode"
            maxlength="6"
            inputmode="numeric"
            autocomplete="one-time-code"
            placeholder="请输入短信中的 6 位数字"
            size="large"
            @keyup.enter="verifySms"
          />
        </el-form-item>
      </el-form>
      <div class="notice-strip">
        验证码最多尝试 5 次。验证成功后，系统会在服务器内部生成并保管该手机号的 DeviceId。
      </div>
      <div class="wizard-actions">
        <el-button @click="step = 1">返回滑块</el-button>
        <el-button type="primary" :loading="verifying" @click="verifySms">验证短信验证码</el-button>
      </div>
    </section>

    <section v-else>
      <el-form label-position="top" @submit.prevent="completeAuthorization">
        <el-form-item label="中国电信服务密码">
          <el-input
            v-model="servicePassword"
            type="password"
            show-password
            maxlength="128"
            autocomplete="off"
            placeholder="请输入电信营业厅服务密码，不是短信验证码"
            size="large"
            @keyup.enter="completeAuthorization"
          />
        </el-form-item>
        <el-form-item label="账户备注（可选）">
          <el-input v-model="note" maxlength="100" placeholder="例如：主卡、备用卡" />
        </el-form-item>
      </el-form>
      <div class="notice-strip">
        点击完成后，系统会验证可信设备、获取 Token 并立即执行一次真实余额、流量和流量包查询。此过程可能需要十余秒。
      </div>
      <div class="wizard-actions">
        <el-button :disabled="completing" @click="closeDialog">取消</el-button>
        <el-button type="primary" :loading="completing" @click="completeAuthorization">
          完成登录并首次查询
        </el-button>
      </div>
    </section>
  </el-dialog>
</template>

<script setup lang="ts">
import { computed, nextTick, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import { ApiException, api } from '../api/client'
import type { Account, Challenge, QueryOutcome } from '../types'

interface Props {
  modelValue: boolean
  mode: 'create' | 'reauth'
  account?: Account | null
}

interface Emits {
  (e: 'update:modelValue', value: boolean): void
  (e: 'completed', result: { account: Account; initial_query: QueryOutcome }): void
}

const props = defineProps<Props>()
const emit = defineEmits<Emits>()

const step = ref(0)
const phone = ref('')
const note = ref('')
const sessionId = ref('')
const challenge = ref<Challenge | null>(null)
const sliderMax = ref(100)
const sliderValue = ref(0)
const sliderReady = ref(false)
const dragStart = ref<number | null>(null)
const dragEnd = ref<number | null>(null)
const dragTrack = ref<string[]>([])
const smsSent = ref(false)
const smsCode = ref('')
const servicePassword = ref('')
const loading = ref(false)
const sending = ref(false)
const verifying = ref(false)
const completing = ref(false)
const errorMessage = ref('')
const infoMessage = ref('')
const backgroundImg = ref<HTMLImageElement | null>(null)
const pieceImg = ref<HTMLImageElement | null>(null)
let sliderGeometry: { backgroundWidth: number; canvasWidth: number; x: number; travel: number } | null = null
let completed = false

const backgroundSrc = computed(() => (challenge.value ? imageSource(challenge.value.background_img) : ''))
const pieceSrc = computed(() => (challenge.value ? imageSource(challenge.value.slider_img) : ''))
const sendReady = computed(() => sliderReady.value && dragStart.value !== null && dragEnd.value !== null && dragTrack.value.length > 0)
const busy = computed(() => loading.value || sending.value || verifying.value || completing.value)

function imageSource(value: string): string {
  if (/^data:image\/(png|jpeg|webp);base64,[A-Za-z0-9+/=\r\n]+$/i.test(value)) return value
  if (/^[A-Za-z0-9+/=\r\n]+$/.test(value)) return `data:image/png;base64,${value.replace(/\s+/g, '')}`
  throw new Error('滑块图片格式无效')
}

function resetState() {
  step.value = 0
  phone.value = props.mode === 'reauth' ? props.account?.phone || '' : ''
  note.value = props.mode === 'reauth' ? props.account?.note || '' : ''
  sessionId.value = ''
  challenge.value = null
  sliderMax.value = 100
  sliderValue.value = 0
  sliderReady.value = false
  sliderGeometry = null
  dragStart.value = null
  dragEnd.value = null
  dragTrack.value = []
  smsSent.value = false
  smsCode.value = ''
  servicePassword.value = ''
  errorMessage.value = ''
  infoMessage.value = ''
  loading.value = false
  sending.value = false
  verifying.value = false
  completing.value = false
  completed = false
}

watch(
  () => props.modelValue,
  (visible) => {
    if (visible) resetState()
  },
)

function onVisibleChange(value: boolean) {
  if (!value && busy.value) return
  emit('update:modelValue', value)
}

function closeDialog() {
  if (busy.value) return
  emit('update:modelValue', false)
}

async function onClosed() {
  if (sessionId.value && !completed) {
    const id = sessionId.value
    sessionId.value = ''
    api.delete(`/onboarding/${id}`).catch(() => undefined)
  }
  servicePassword.value = ''
  smsCode.value = ''
  challenge.value = null
}

function showError(error: unknown, fallback: string) {
  if (error instanceof ApiException) {
    errorMessage.value = error.message
  } else if (error instanceof Error && error.message) {
    errorMessage.value = error.message
  } else {
    errorMessage.value = fallback
  }
}

async function requestChallenge() {
  errorMessage.value = ''
  infoMessage.value = ''
  if (!/^[0-9]{11}$/.test(phone.value.trim())) {
    errorMessage.value = '请输入 11 位手机号'
    return
  }
  loading.value = true
  try {
    const data = await api.post<{ session_id: string; challenge: Challenge }>('/onboarding/challenge', {
      phone: phone.value.trim(),
      account_id: props.mode === 'reauth' ? props.account?.id ?? null : null,
    })
    sessionId.value = data.session_id
    await applyChallenge(data.challenge)
    step.value = 1
    infoMessage.value = '已获取官方滑块，请手动拖动到缺口位置后发送短信。'
  } catch (error) {
    showError(error, '获取滑块失败，请稍后重试')
  } finally {
    loading.value = false
  }
}

async function applyChallenge(data: Challenge) {
  // The image elements only exist after step 1 is rendered.
  step.value = 1
  challenge.value = data
  sliderReady.value = false
  sliderValue.value = 0
  sliderMax.value = 100
  dragStart.value = null
  dragEnd.value = null
  dragTrack.value = []
  sliderGeometry = null
  await nextTick()
  const background = backgroundImg.value
  const piece = pieceImg.value
  if (!background || !piece) throw new Error('滑块图片尚未加载')
  await Promise.all([
    background.decode().catch(() => undefined),
    piece.decode().catch(() => undefined),
  ])
  if (background.naturalWidth <= 0 || piece.naturalWidth <= 0) {
    throw new Error('滑块图片加载失败')
  }
  const bounds = opaqueBounds(piece)
  const travel = background.naturalWidth - bounds.width
  if (background.naturalWidth <= 0 || travel <= 0) throw new Error('滑块图片尺寸无效')
  sliderGeometry = {
    backgroundWidth: background.naturalWidth,
    canvasWidth: piece.naturalWidth,
    x: bounds.x,
    travel,
  }
  sliderMax.value = travel
  sliderValue.value = 0
  sliderReady.value = true
  movePiece()
}

function opaqueBounds(image: HTMLImageElement) {
  const canvas = document.createElement('canvas')
  canvas.width = image.naturalWidth
  canvas.height = image.naturalHeight
  const context = canvas.getContext('2d')
  if (!context || canvas.width <= 0 || canvas.height <= 0) throw new Error('滑块图片尺寸无效')
  context.drawImage(image, 0, 0)
  const pixels = context.getImageData(0, 0, canvas.width, canvas.height).data
  let left = canvas.width
  let top = canvas.height
  let right = -1
  let bottom = -1
  for (let y = 0; y < canvas.height; y += 1) {
    for (let x = 0; x < canvas.width; x += 1) {
      if (pixels[(y * canvas.width + x) * 4 + 3] > 128) {
        left = Math.min(left, x)
        top = Math.min(top, y)
        right = Math.max(right, x)
        bottom = Math.max(bottom, y)
      }
    }
  }
  if (right < left || bottom < top) throw new Error('滑块图片没有可识别内容')
  return { x: left, y: top, width: right - left + 1, height: bottom - top + 1 }
}

function movePiece() {
  if (!sliderGeometry || !backgroundImg.value || !pieceImg.value) return
  const scale = backgroundImg.value.clientWidth / sliderGeometry.backgroundWidth
  const normalized = sliderMax.value > 0 ? sliderValue.value / sliderMax.value : 0
  const nativeLeft = normalized * sliderGeometry.travel - sliderGeometry.x
  pieceImg.value.style.width = `${sliderGeometry.canvasWidth * scale}px`
  pieceImg.value.style.left = `${nativeLeft * scale}px`
}

function beginDrag() {
  if (step.value !== 1 || smsSent.value || !sliderReady.value) return
  if (dragStart.value === null) {
    dragStart.value = Date.now()
    dragEnd.value = null
    dragTrack.value = []
  }
}

function onSliderInput() {
  if (!sliderGeometry) return
  beginDrag()
  const normalized = sliderMax.value > 0 ? sliderValue.value / sliderMax.value : 0
  movePiece()
  dragTrack.value.push(`${normalized.toFixed(3)}#0.000#${Date.now()}`)
  dragEnd.value = Date.now()
}

async function refreshChallenge() {
  if (!sessionId.value || smsSent.value) return
  errorMessage.value = ''
  infoMessage.value = ''
  loading.value = true
  try {
    const data = await api.post<{ challenge: Challenge }>(`/onboarding/${sessionId.value}/refresh`)
    await applyChallenge(data.challenge)
    infoMessage.value = '滑块已刷新，请重新拖动。'
  } catch (error) {
    showError(error, '刷新滑块失败，请重新开始授权')
  } finally {
    loading.value = false
  }
}

async function sendSms() {
  errorMessage.value = ''
  if (!sessionId.value || !sendReady.value || dragStart.value === null || dragEnd.value === null) {
    errorMessage.value = '请先手动拖动滑块到缺口位置'
    return
  }
  const distance = sliderMax.value > 0 ? sliderValue.value / sliderMax.value : 0
  sending.value = true
  try {
    await api.post(`/onboarding/${sessionId.value}/send-sms`, {
      distance,
      track: dragTrack.value.join('%'),
      start_time: dragStart.value,
      end_time: dragEnd.value,
    })
    smsSent.value = true
    infoMessage.value = '短信请求已提交。请查收 6 位验证码，不要重复发送。'
  } catch (error) {
    showError(error, '短信发送失败，请刷新滑块后重试')
    infoMessage.value = ''
  } finally {
    sending.value = false
  }
}

async function verifySms() {
  errorMessage.value = ''
  if (!/^[0-9]{6}$/.test(smsCode.value.trim())) {
    errorMessage.value = '请输入 6 位短信验证码'
    return
  }
  verifying.value = true
  try {
    await api.post(`/onboarding/${sessionId.value}/verify-sms`, { code: smsCode.value.trim() })
    smsCode.value = ''
    step.value = 3
    infoMessage.value = '短信验证成功。请输入电信服务密码以完成可信设备登录和首次查询。'
  } catch (error) {
    showError(error, '短信验证码验证失败')
  } finally {
    verifying.value = false
  }
}

async function completeAuthorization() {
  errorMessage.value = ''
  if (!servicePassword.value) {
    errorMessage.value = '请输入中国电信服务密码'
    return
  }
  completing.value = true
  try {
    const result = await api.post<{ account: Account; initial_query: QueryOutcome }>(
      `/onboarding/${sessionId.value}/complete`,
      { service_password: servicePassword.value, note: note.value },
    )
    completed = true
    servicePassword.value = ''
    emit('completed', result)
    emit('update:modelValue', false)
    if (result.initial_query.status === 'success') {
      ElMessage.success('授权完成，首次真实查询成功')
    } else {
      ElMessage.warning(`授权完成，但首次查询失败：${result.initial_query.error_message || '请稍后手动查询'}`)
    }
  } catch (error) {
    showError(error, '完成授权失败，请检查服务密码后重试')
  } finally {
    completing.value = false
  }
}
</script>
