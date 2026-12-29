import { lazy, Suspense, useCallback, useEffect, useMemo, useState } from 'react'
import amfoLogo from './assets/amfo-logo.png?inline'
import amfoSeal from './assets/amfo-seal.png?inline'
import amfoSignature from './assets/amfo-signature.png?inline'
import ForgotPassword from './ForgotPassword'
import { buildQuotationPdf } from './quotationPdf'
import './App.css'

const RouteMap = lazy(() => import('./RouteMap'))
const API_BASE_URL = import.meta.env.VITE_API_BASE_URL || 'http://127.0.0.1:8000'
const SUPPORT_EMAIL = 'amfosupport@gmail.com'
const REQUIRED_SUPPORTING_DOCUMENT_TYPES = [
  'Commercial Invoice',
  'Packing List',
]
const ROUTE_RESULT_PAGE_SIZE = 12
const SUPPORTING_DOCUMENT_TYPES = [
  'Commercial Invoice',
  'Packing List',
  'Certificate of Origin',
  'Other Supporting Document',
]
const CUSTOMS_STATUS_LABELS = {
  PENDING_VERIFICATION: 'Pending Verification',
  VALID: 'Valid',
  WARNING: 'Warning',
  RESTRICTED: 'Restricted',
}
const SHIPMENT_STATUSES = [
  'Not booked',
  'Booked',
  'Departed origin',
  'In transit',
  'Arrived at destination port',
  'Delivered',
]
const QUOTATION_STATUS_LABELS = {
  PENDING_APPROVAL: 'Pending',
  DRAFT: 'Draft',
  SUBMITTED: 'Submitted',
  UNDER_REVIEW: 'Under Review',
  CHANGES_REQUESTED: 'Changes Requested',
  REVISION_REQUIRED: 'In Review',
  RESUBMITTED: 'Resubmitted',
  APPROVED: 'Approved',
  CANCELLED: 'Rejected',
  REJECTED: 'Rejected',
}
const QUOTATION_STATUS_ORDER = [
  'Pending',
  'Submitted',
  'Changes Requested',
  'Resubmitted',
  'Approved',
  'Rejected',
]
const HIDDEN_DASHBOARD_STATUSES = new Set([
  'Draft',
  'Under Review',
  'In Review',
])
const QUOTATION_STATUS_COLORS = {
  Pending: '#dfa337',
  Submitted: '#547f95',
  'Changes Requested': '#c47a38',
  Resubmitted: '#338da0',
  Approved: '#19836f',
  Rejected: '#c45d53',
}
const PENDING_REVIEW_STATUSES = new Set([
  'Pending',
  'Submitted',
  'Under Review',
  'In Review',
  'Resubmitted',
])

function getTimeBasedWelcome(date) {
  const hour = date.getHours()
  if (hour < 12) {
    return {
      greeting: 'Good morning',
      message: 'A new day brings fresh opportunities. Let’s move your freight forward.',
    }
  }
  if (hour < 17) {
    return {
      greeting: 'Good afternoon',
      message: 'You’re making progress. Keep your freight network moving smoothly.',
    }
  }
  return {
    greeting: 'Good evening',
    message: 'Every step forward matters. Let’s keep your freight operations on track.',
  }
}

async function apiRequest(path, options = {}) {
  let response
  try {
    response = await fetch(`${API_BASE_URL}${path}`, {
      credentials: 'include',
      headers: { 'Content-Type': 'application/json' },
      ...options,
    })
  } catch (error) {
    if (error.name === 'AbortError') throw error
    throw new Error('Could not connect to the AMFO server. Check that the backend is running.')
  }

  let data
  try {
    data = await response.json()
  } catch {
    throw new Error('The AMFO server returned an invalid response.')
  }
  if (!response.ok) {
    const detail = typeof data.detail === 'string'
      ? data.detail
      : Array.isArray(data.detail)
        ? data.detail.map((item) => item?.msg).filter(Boolean).join(' ')
        : null
    const error = new Error(detail || `The request failed (${response.status}).`)
    error.status = response.status
    throw error
  }
  return data
}

async function uploadSupportingDocument(quoteId, documentType, file) {
  const extension = file.name.toLowerCase().split('.').pop()
  const contentType = file.type || ({
    pdf: 'application/pdf',
    png: 'image/png',
    jpg: 'image/jpeg',
    jpeg: 'image/jpeg',
  }[extension] || '')
  const response = await fetch(
    `${API_BASE_URL}/api/quotations/${quoteId}/customs-documents`,
    {
      method: 'POST',
      credentials: 'include',
      headers: {
        'Content-Type': contentType,
        'X-Document-Type': documentType,
        'X-File-Name': encodeURIComponent(file.name),
      },
      body: file,
    },
  )
  let result
  try {
    result = await response.json()
  } catch {
    throw new Error(`The server returned an invalid response while uploading ${documentType}.`)
  }
  if (!response.ok) {
    throw new Error(result.detail || `Could not upload ${documentType} (${response.status}).`)
  }
  return result.document
}

async function uploadSupportingDocuments(quoteId, supportingFiles = {}) {
  for (const [documentType, file] of Object.entries(supportingFiles)) {
    await uploadSupportingDocument(quoteId, documentType, file)
  }
}

function openSupportingFile(file) {
  const previewUrl = URL.createObjectURL(file)
  const link = document.createElement('a')
  link.href = previewUrl
  link.target = '_blank'
  link.rel = 'noopener noreferrer'
  document.body.append(link)
  link.click()
  link.remove()
  window.setTimeout(() => URL.revokeObjectURL(previewUrl), 60_000)
}

async function requestCaptchaChallenge() {
  return apiRequest('/api/auth/captcha')
}

function formatUsd(value) {
  return new Intl.NumberFormat('en-US', {
    style: 'currency',
    currency: 'USD',
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  }).format(value)
}

function formatDateInput(date) {
  const year = date.getFullYear()
  const month = String(date.getMonth() + 1).padStart(2, '0')
  const day = String(date.getDate()).padStart(2, '0')
  return `${year}-${month}-${day}`
}

function dateKey(date) {
  return `${date.getFullYear()}-${date.getMonth()}-${date.getDate()}`
}

function isAccountActive(account) {
  return account.is_active !== false && account.is_active !== 0
}

async function downloadQuotationPdf(quote, routeInfo = null) {
  try {
    createQuotationPdf(quote, routeInfo)
  } catch (error) {
    window.alert(`Could not generate the quotation PDF: ${error.message}`)
  }
}

function createQuotationPdf(quote, routeInfo) {
  const pdf = buildQuotationPdf(quote, routeInfo, {
    logo: amfoLogo,
    seal: amfoSeal,
    signature: amfoSignature,
  })
  const filename = String(quote.id || 'quotation').replace(/[^\w-]/g, '_')
  pdf.save(`${filename}.pdf`)
}

function quoteFromApi(quote) {
  const createdAt = new Date(`${quote.created_at.replace(' ', 'T')}Z`)
  const isValid = !Number.isNaN(createdAt.getTime())

  const dayOfWeek = isValid
    ? createdAt.toLocaleDateString(undefined, { weekday: 'long' })
    : ''
  const dateFormatted = isValid
    ? createdAt.toLocaleDateString(undefined, { year: 'numeric', month: 'short', day: 'numeric' })
    : quote.created_at.split(' ')[0]

  const transitDays = quote.transit_days
  const etaDate = isValid ? new Date(createdAt.getTime() + transitDays * 24 * 60 * 60 * 1000) : null
  const etaDayOfWeek = etaDate ? etaDate.toLocaleDateString(undefined, { weekday: 'long' }) : ''
  const etaDateFormatted = etaDate ? etaDate.toLocaleDateString(undefined, { year: 'numeric', month: 'short', day: 'numeric' }) : ''
  const totalQuotation = quote.total_quotation_usd
  const amount = totalQuotation == null
    ? 'Pricing unavailable'
    : formatUsd(totalQuotation)

  const canonicalStatus = quote.canonical_status || quote.status
  return {
    rawId: quote.id,
    id: quote.quote_number,
    company: quote.customer_name,
    customerEmail: quote.customer_email || '',
    routeId: quote.route_id,
    route: `${quote.origin} → ${quote.destination}`,
    origin: quote.origin,
    destination: quote.destination,
    originPort: quote.origin_port,
    destinationPort: quote.destination_port,
    cargo: quote.cargo_type,
    cargoSource: quote.cargo_source || 'catalog',
    cargoVerificationId: quote.cargo_verification_id || null,
    cargoRestrictionType: quote.cargo_restriction_type || '',
    cargoClassificationStatus: quote.cargo_classification_status || 'UNKNOWN',
    cargoReason: quote.cargo_reason || '',
    hsCode: quote.hs_code || '',
    customsStatus: CUSTOMS_STATUS_LABELS[quote.customs_status] || 'Pending Verification',
    customsStatusCode: quote.customs_status || 'PENDING_VERIFICATION',
    customsStatusComment: quote.customs_status_comment || '',
    containers: quote.containers,
    baseRate: quote.base_freight_usd_per_container,
    sellingRate: quote.selling_price_per_container_usd,
    pricing: quote.pricing,
    margin: quote.margin,
    weather: quote.weather,
    totalCost: quote.total_cost_usd,
    totalBaseFreight: quote.estimated_total_freight_usd,
    totalAdditionalCharges: quote.total_additional_charges_usd,
    totalProfit: quote.total_profit_usd,
    totalQuotation,
    pricingError: quote.pricing_error,
    pricingCheckedAt: quote.pricing_checked_at,
    adminComment: quote.admin_comment || '',
    priceChanged: quote.price_changed === true,
    marginChanged: quote.margin_changed === true,
    weatherChanged: quote.weather_changed === true,
    livePricingSummary: quote.live_pricing_summary,
    originalPricingSummary: quote.original_pricing_summary,
    liveWeather: quote.live_weather,
    createdAt: quote.created_at,
    approvedAt: quote.approved_at || quote.created_at,
    approvalRecordedAt: quote.approved_at || null,
    date: dateFormatted,
    dayOfWeek: dayOfWeek,
    transitDays: transitDays,
    distanceNm: quote.distance_nm,
    carrier: quote.carrier || 'Not provided',
    transshipments: quote.transshipments,
    viaPorts: quote.via_ports || [],
    serviceFrequency: quote.service_frequency || 'Not provided',
    scheduleReliability: quote.schedule_reliability_pct,
    estimatedCo2: quote.estimated_co2_kg_per_container,
    etaDate: etaDateFormatted,
    etaDayOfWeek: etaDayOfWeek,
    etaFull: etaDate ? `${etaDayOfWeek}, ${etaDateFormatted}` : 'Estimated in transit',
    amount,
    status: QUOTATION_STATUS_LABELS[canonicalStatus] || quote.status,
    canonicalStatus,
    statusLabel: QUOTATION_STATUS_LABELS[canonicalStatus] || quote.status,
    version: quote.version || 1,
    changeReason: quote.change_reason || '',
    alternativeOptions: quote.alternative_options || [],
    expiresAt: quote.expires_at || '',
    reviewUrl: quote.review_url || `/quotations/${quote.id}/review`,
    originalData: quote.original_data || null,
    updatedData: quote.updated_data || null,
    shipmentStatus: quote.shipment_status || 'Not booked',
    shipmentUpdatedAt: quote.shipment_status_updated_at
      ? new Date(`${quote.shipment_status_updated_at.replace(' ', 'T')}Z`).toLocaleDateString()
      : '',
  }
}

function PricingBreakdown({ quote, customerView = false }) {
  if (!quote.pricing || !quote.margin) {
    return (
      <details className="pricing-breakdown">
        <summary>Pricing breakdown unavailable</summary>
        <p>{quote.pricingError || quote.pricing_error || 'Pricing data is unavailable for this route.'}</p>
      </details>
    )
  }

  const totalCost = quote.totalCost ?? quote.total_cost_usd
  const totalProfit = quote.totalProfit ?? quote.total_profit_usd
  const totalQuotation = quote.totalQuotation ?? quote.total_quotation_usd
  const baseFreight = Number(quote.pricing.base_freight_usd)
  const demandAdjustedCost = Number(quote.pricing.demand_adjusted_cost_usd)
  const additionalCharges = quote.pricing.base_freight_usd != null
    && quote.pricing.demand_adjusted_cost_usd != null
    && Number.isFinite(baseFreight)
    && Number.isFinite(demandAdjustedCost)
    ? demandAdjustedCost - baseFreight
    : null
  const formatPricingAmount = (value) => {
    const amount = Number(value)
    return value != null && Number.isFinite(amount)
      ? formatUsd(amount)
      : 'Not available'
  }
  const rows = customerView
    ? [
      ['Base freight / container', formatPricingAmount(quote.pricing.base_freight_usd)],
      [
        'Additional charges / container',
        additionalCharges == null ? 'Not available' : formatUsd(additionalCharges),
      ],
    ]
    : [
      ['Base freight / container', formatUsd(quote.pricing.base_freight_usd)],
      ['Fuel surcharge / container', formatUsd(quote.pricing.fuel_surcharge_usd)],
      ['Additional port charges', formatUsd(quote.pricing.port_charge_usd)],
      ['Risk surcharge / container', formatUsd(quote.pricing.risk_surcharge_usd)],
      ['Operating cost / container', formatUsd(quote.pricing.operating_cost_usd)],
      ['Demand factor', quote.pricing.demand_factor.toFixed(2)],
      ['Demand-adjusted cost / container', formatUsd(quote.pricing.demand_adjusted_cost_usd)],
      ['Selling price / container', formatUsd(quote.margin.selling_price_per_container_usd)],
      ['Total cost', formatUsd(totalCost)],
    ]
  if (!customerView && totalProfit != null) rows.push(['Total profit', formatUsd(totalProfit)])
  rows.push(['Final quotation', formatUsd(totalQuotation)])

  return (
    <details
      className={`pricing-breakdown${customerView ? ' customer-pricing-breakdown' : ''}`}
      open={customerView}
    >
      <summary>{customerView ? 'Price breakdown' : 'View pricing breakdown'}</summary>
      <dl className="pricing-breakdown-list">
        {rows.map(([label, value]) => (
          <div key={label}>
            <dt>{label}</dt>
            <dd>{value}</dd>
          </div>

        ))}
      </dl>
    </details>
  )
}

function RecheckComparison({ quote, onClose }) {
    const oldPricing = quote.originalPricingSummary
    const livePricing = quote.livePricingSummary
    const oldWeather = quote.weather
    const liveWeather = quote.liveWeather
    if (!oldPricing || !livePricing) return null

    const priceChanged = quote.priceChanged
    const marginChanged = quote.marginChanged
    const weatherChanged = quote.weatherChanged
    const pricingChanged = priceChanged || marginChanged

    return (
      <section className="recheck-comparison" aria-label="Old and latest quotation comparison">
        <header>
          <div>
            <span className="recheck-kicker">RE-CHECK RESULT</span>
            <strong>Old versus latest changes</strong>
          </div>
          <div className="recheck-header-actions">
            <span className="recheck-result-count">
              {[priceChanged, marginChanged, weatherChanged].filter(Boolean).length} changes
            </span>
            <button type="button" className="recheck-close" aria-label="Close price and weather comparison" onClick={onClose}>
              <Icon name="close" size={15} />
            </button>
          </div>
        </header>

        <div className={`recheck-comparison-grid${pricingChanged ? '' : ' single'}`}>
          {pricingChanged ? (
            <>
              <article className={`recheck-side ${priceChanged ? 'changed' : ''}`}>
                <span className="recheck-side-label">Submitted quotation</span>
                <strong>{formatUsd(oldPricing.total_quotation_usd)}</strong>
                <dl>
                  <div><dt>Base freight / container</dt><dd>{formatUsd(oldPricing.base_freight_usd)}</dd></div>
                  <div>
                    <dt>Additional charges / container</dt>
                    <dd>{formatUsd(oldPricing.demand_adjusted_cost_usd - oldPricing.base_freight_usd)}</dd>
                  </div>
                </dl>
              </article>

              <article className="recheck-side changed">
                <span className="recheck-side-label">Latest quotation</span>
                <strong>{formatUsd(livePricing.total_quotation_usd)}</strong>
                <dl>
                  <div><dt>Base freight / container</dt><dd>{formatUsd(livePricing.base_freight_usd)}</dd></div>
                  <div>
                    <dt>Additional charges / container</dt>
                    <dd>{formatUsd(livePricing.demand_adjusted_cost_usd - livePricing.base_freight_usd)}</dd>
                  </div>
                </dl>
              </article>
            </>
          ) : (
            <article className="recheck-side">
              <span className="recheck-side-label">Pricing unchanged</span>
              <dl>
                <div>
                  <dt>Base freight / container</dt>
                  <dd>{formatUsd(livePricing.base_freight_usd)}</dd>
                </div>
                <div>
                  <dt>Additional charges / container</dt>
                  <dd>{formatUsd(livePricing.demand_adjusted_cost_usd - livePricing.base_freight_usd)}</dd>
                </div>
                <div className="recheck-total-row">
                  <dt>Final quotation</dt>
                  <dd>{formatUsd(livePricing.total_quotation_usd)}</dd>
                </div>
              </dl>
            </article>
          )}
        </div>

        <div className="recheck-change-tags">
          <span className={priceChanged ? 'changed' : ''}>{priceChanged ? 'Price changed' : 'Price unchanged'}</span>
          <span className={marginChanged ? 'changed' : ''}>{marginChanged ? 'Margin changed' : 'Margin unchanged'}</span>
          <span className={weatherChanged ? 'changed' : ''}>{weatherChanged ? 'Weather changed' : 'Weather unchanged'}</span>
        </div>

        {liveWeather && (
          <div className="recheck-weather-grid">
            <article>
              <span>Submitted weather</span>
              <strong>{oldWeather?.weather_risk || 'Not available'}</strong>
              <small>{oldWeather?.weather_condition || 'No weather snapshot'}</small>
            </article>
            <article className={weatherChanged ? 'changed' : ''}>
              <span>Latest weather</span>
              <strong>{liveWeather.weather_risk || 'Not available'}</strong>
              <small>{liveWeather.weather_condition || 'No current weather'}</small>
            </article>
          </div>
        )}
      </section>
    )
}

function getRouteWeatherRisk(route) {
    const risk = route.weather?.status === 'success'
      ? String(route.weather.weather_risk || '').toUpperCase()
      : ''
    if (!['LOW', 'MEDIUM', 'HIGH'].includes(risk)) {
      return { label: 'Unavailable', className: 'unavailable' }
    }
    return {
      label: `${risk[0]}${risk.slice(1).toLowerCase()} risk`,
      className: risk.toLowerCase(),
    }
}

function getRouteRecommendationLabel(route) {
  const recommendation = String(route.recommendation_type || '').trim()
  if (recommendation) return recommendation
  return Number(route.recommendation_rank) === 1 ? 'Recommended' : 'Alternative'
}

function WeatherBreakdown({ quote, open = false }) {
  const weather = quote?.weather
  if (!weather) return null

  if (weather.status !== 'success') {
    return (
      <details className="pricing-breakdown" open={open}>
        <summary>Weather assessment unavailable</summary>
        <p>{weather.message || 'Weather data is unavailable for this route.'}</p>
      </details>
    )
  }

  const rows = [
    ['Region', weather.region],
    ['Condition', weather.weather_condition],
    ['Wind speed', `${weather.wind_speed_knots.toFixed(1)} knots`],
    ['Wave height', `${weather.wave_height_m.toFixed(1)} m`],
    ['Visibility', `${weather.visibility_km.toFixed(1)} km`],
    ['Storm probability', `${weather.storm_probability_percent.toFixed(1)}%`],
    ['Weather risk', weather.weather_risk],
    ['Risk points', String(weather.risk_points)],
    ['Recommendation', weather.recommendation],
  ]

  return (
    <details className="pricing-breakdown">
      <summary>View weather assessment</summary>
      <dl className="pricing-breakdown-list">
        {rows.map(([label, value]) => (
          <div key={label}>
            <dt>{label}</dt>
            <dd>{value}</dd>
          </div>
        ))}
      </dl>
    </details>
  )
}

function formatDocumentStatus(status) {
  return {
    PENDING: 'Pending Verification',
    APPROVED: 'Verified',
    REJECTED: 'Rejected',
    NOT_UPLOADED: 'Not uploaded',
  }[status] || status
}

async function downloadCustomsDocument(documentRecord) {
  const response = await fetch(
    `${API_BASE_URL}/api/customs-documents/${documentRecord.id}/download`,
    { credentials: 'include' },
  )
  if (!response.ok) {
    let message = `Could not download document (${response.status}).`
    try {
      const body = await response.json()
      if (body.detail) message = body.detail
    } catch {
      // Keep the explicit HTTP status message when the server response is not JSON.
    }
    throw new Error(message)
  }
  const downloadUrl = URL.createObjectURL(await response.blob())
  const link = document.createElement('a')
  link.href = downloadUrl
  link.download = documentRecord.original_filename
  document.body.append(link)
  link.click()
  link.remove()
  URL.revokeObjectURL(downloadUrl)
}

function CustomsDocumentPreview({ documentRecord, onClose }) {
  const [previewUrl, setPreviewUrl] = useState('')
  const [error, setError] = useState('')
  const [isLoading, setIsLoading] = useState(true)

  useEffect(() => {
    let active = true
    let objectUrl = ''
    fetch(
      `${API_BASE_URL}/api/customs-documents/${documentRecord.id}/download`,
      { credentials: 'include' },
    ).then(async (response) => {
      if (!response.ok) {
        let message = `Could not open document (${response.status}).`
        try {
          const body = await response.json()
          if (body.detail) message = body.detail
        } catch {
          // Keep the explicit HTTP status message when the server response is not JSON.
        }
        throw new Error(message)
      }
      const loadedObjectUrl = URL.createObjectURL(await response.blob())
      if (active) {
        objectUrl = loadedObjectUrl
        setPreviewUrl(loadedObjectUrl)
      } else {
        URL.revokeObjectURL(loadedObjectUrl)
      }
    }).catch((previewError) => {
      if (active) setError(previewError.message)
    }).finally(() => {
      if (active) setIsLoading(false)
    })

    return () => {
      active = false
      if (objectUrl) URL.revokeObjectURL(objectUrl)
    }
  }, [documentRecord.id])

  const isImage = documentRecord.content_type?.startsWith('image/')

  return (
    <div className="modal-backdrop" onMouseDown={(event) => { if (event.target === event.currentTarget) onClose() }}>
      <section
        className="quote-modal customs-document-preview"
        role="dialog"
        aria-modal="true"
        aria-labelledby="customs-document-preview-title"
        onKeyDown={(event) => { if (event.key === 'Escape') onClose() }}
        tabIndex={-1}
      >
        <div className="modal-heading">
          <div>
            <div className="form-kicker">SUPPORTING DOCUMENT</div>
            <h2 id="customs-document-preview-title">{documentRecord.document_type}</h2>
            <p>{documentRecord.original_filename}</p>
          </div>
          <button className="icon-button" type="button" aria-label="Close document preview" onClick={onClose}>
            <Icon name="close" size={18} />
          </button>
        </div>
        <div className="customs-document-preview-body">
          {isLoading
            ? <p className="customs-admin-empty">Opening document…</p>
            : error
              ? <p className="quote-error" role="alert">{error}</p>
              : isImage
                ? <img src={previewUrl} alt={documentRecord.original_filename} />
                : <iframe src={previewUrl} title={documentRecord.original_filename} />}
        </div>
        <div className="modal-actions">
          <button className="secondary-button" type="button" onClick={() => downloadCustomsDocument(documentRecord)}>
            <Icon name="download" size={14} /> Download
          </button>
        </div>
      </section>
    </div>
  )
}

function CustomerCustomsDocuments({ quote, openByDefault = false }) {
  const [documents, setDocuments] = useState([])
  const [assessment, setAssessment] = useState(null)
  const [previewDocument, setPreviewDocument] = useState(null)
  const [error, setError] = useState('')
  const [assessmentError, setAssessmentError] = useState('')
  const [documentQuery, setDocumentQuery] = useState('')
  const [uploadError, setUploadError] = useState('')
  const [uploadingType, setUploadingType] = useState('')
  const [pendingReplacementFiles, setPendingReplacementFiles] = useState({})
  const [isSubmittingReplacements, setIsSubmittingReplacements] = useState(false)
  const [isLoading, setIsLoading] = useState(true)
  const [refreshKey, setRefreshKey] = useState(0)

  useEffect(() => {
    let active = true
    Promise.allSettled([
      apiRequest(`/api/quotations/${quote.rawId}/customs-documents`),
      apiRequest(`/api/quotations/${quote.rawId}/customs-assessment`),
    ]).then(([documentsResult, assessmentResult]) => {
      if (!active) return
      if (documentsResult.status === 'fulfilled') {
        setDocuments(documentsResult.value.documents)
        setError('')
      } else {
        setError(documentsResult.reason.message)
      }
      if (assessmentResult.status === 'fulfilled') {
        setAssessment(assessmentResult.value.assessment)
        setAssessmentError('')
      } else {
        setAssessmentError(assessmentResult.reason.message)
      }
    }).finally(() => {
      if (active) setIsLoading(false)
    })
    return () => { active = false }
  }, [quote.rawId, quote.customsStatusCode, quote.customsStatusComment, refreshKey])

  if (isLoading) {
    return <section className="customer-customs-documents">Loading supporting documents…</section>
  }
  if (error) {
    return <section className="customer-customs-documents customs-assessment-error" role="alert">{error}</section>
  }

  const latestDocumentByType = new Map()
  for (const item of documents) {
    if (!latestDocumentByType.has(item.document_type)) {
      latestDocumentByType.set(item.document_type, item)
    }
  }
  const documentTypesToUpload = SUPPORTING_DOCUMENT_TYPES.filter((documentType) => {
    const latestDocument = latestDocumentByType.get(documentType)
    return latestDocument
      ? latestDocument.status === 'REJECTED'
      : REQUIRED_SUPPORTING_DOCUMENT_TYPES.includes(documentType)
  })
  const normalizedDocumentQuery = documentQuery.trim().toLowerCase()
  const filteredAssessmentDocuments = (assessment?.documents || []).filter((item) => (
    `${item.document_type} ${item.status} ${item.original_filename || ''} ${item.admin_comment || ''}`
      .toLowerCase()
      .includes(normalizedDocumentQuery)
  ))
  const filteredDocuments = documents.filter((item) => (
    `${item.document_type} ${item.status} ${item.original_filename} ${item.admin_comment || ''}`
      .toLowerCase()
      .includes(normalizedDocumentQuery)
  ))
  const filteredDocumentTypesToUpload = documentTypesToUpload.filter((documentType) => (
    documentType.toLowerCase().includes(normalizedDocumentQuery)
  ))

  function stageReplacementDocument(documentType, file) {
    if (!file) return
    setUploadError('')
    setPendingReplacementFiles((current) => ({
      ...current,
      [documentType]: file,
    }))
  }

  async function submitReplacementDocuments() {
    const replacements = Object.entries(pendingReplacementFiles)
    if (!replacements.length) return
    setIsSubmittingReplacements(true)
    setUploadError('')
    try {
      for (const [documentType, file] of replacements) {
        setUploadingType(documentType)
        const uploaded = await uploadSupportingDocument(quote.rawId, documentType, file)
        setDocuments((current) => [uploaded, ...current])
        setPendingReplacementFiles((current) => {
          const next = { ...current }
          delete next[documentType]
          return next
        })
      }
      setIsLoading(true)
      setRefreshKey((current) => current + 1)
    } catch (uploadFailure) {
      setUploadError(uploadFailure.message)
    } finally {
      setUploadingType('')
      setIsSubmittingReplacements(false)
    }
  }

  return (
    <>
    <details className="pricing-breakdown customer-customs-documents" open={openByDefault}>
      <summary>View customs report &amp; documents ({documents.length})</summary>
      {assessment && <section className="customs-customer-report" aria-label="Customs report">
        <div className="customs-customer-report-heading">
          <strong>Customs report · {assessment.route_id}</strong>
          <button
            type="button"
            className="download-pdf-button"
            onClick={() => downloadQuotationPdf(quote)}
          >
            <Icon name="download" size={13} /> Download PDF
          </button>
        </div>
        <dl className="pricing-breakdown-list">
          <div><dt>Route ID</dt><dd>{assessment.route_id}</dd></div>
          <div><dt>Cargo type</dt><dd>{assessment.cargo_type}</dd></div>
          <div><dt>HS code submitted</dt><dd>{assessment.hs_code ? 'Yes' : 'No'}</dd></div>
          <div><dt>Customs status</dt><dd>{CUSTOMS_STATUS_LABELS[assessment.admin_customs_status] || assessment.admin_customs_status}</dd></div>
          <div><dt>Restricted cargo</dt><dd>{assessment.cargo_classification_status === 'RESTRICTED' ? 'Yes' : 'No'}</dd></div>
          <div><dt>Restriction type</dt><dd>{assessment.cargo_restriction_type || 'None'}</dd></div>
        </dl>
        <label className="customs-document-search">
          <span>Search supporting documents</span>
          <input
            type="search"
            placeholder="Search document name, filename, or status"
            value={documentQuery}
            onChange={(event) => setDocumentQuery(event.target.value)}
          />
        </label>
        <ul className="customs-upload-list" aria-label="Customs document assessment">
          {filteredAssessmentDocuments.map((item) => (
            <li
              key={item.document_type}
              className={item.status === 'PENDING'
                || item.status === 'REJECTED'
                || (item.required && item.status !== 'APPROVED')
                ? 'customs-upload-needs-attention'
                : ''}
              title={item.status === 'PENDING'
                || item.status === 'REJECTED'
                || (item.required && item.status !== 'APPROVED')
                ? 'Needs attention'
                : undefined}
            >
              <span>
                <strong>{item.document_type}{item.required ? ' · Required' : ' · Optional'}</strong>
                <small>{item.status === 'NOT_UPLOADED' ? 'No' : 'Yes'}</small>
              </span>
            </li>
          ))}
        </ul>
        {!filteredAssessmentDocuments.length && <p>No supporting documents match this search.</p>}
        {assessmentError && <p className="quote-error" role="alert">{assessmentError}</p>}
      </section>}
      {!assessment && assessmentError && <p className="quote-error" role="alert">{assessmentError}</p>}
      <button type="button" className="view-all customs-report-refresh" onClick={() => {
        setIsLoading(true)
        setRefreshKey((current) => current + 1)
      }}>
        Refresh customs report
      </button>
      {filteredDocuments.length ? (
        <ul className="customs-upload-list">
          {filteredDocuments.map((item) => (
            <li key={item.id}>
              <span><strong>{item.document_type}</strong><small>{item.original_filename} · {new Date(`${item.uploaded_at.replace(' ', 'T')}Z`).toLocaleString()}</small>
                {item.admin_comment && <small>{item.status === 'REJECTED' ? 'Rejected: ' : 'Admin note: '}{item.admin_comment}</small>}
              </span>
              <span className={`customs-upload-status customs-upload-status-${item.status.toLowerCase()}`}>{formatDocumentStatus(item.status)}</span>
              <button type="button" className="view-all" onClick={() => setPreviewDocument(item)}>View</button>
            </li>
          ))}
        </ul>
      ) : <p>{documents.length ? 'No uploaded documents match this search.' : 'No supporting documents were uploaded with this quotation.'}</p>}
      {filteredDocumentTypesToUpload.length > 0 && (
        <section className="customs-customer-replacements" aria-label="Upload or replace supporting documents">
          <strong>Documents needing your attention</strong>
          <p>Select replacement files, review them, then submit. Selecting a file does not upload it yet.</p>
          {filteredDocumentTypesToUpload.map((documentType) => (
            <label key={documentType}>
              <span>{latestDocumentByType.has(documentType) ? 'Replace' : 'Upload'} {documentType}
                {REQUIRED_SUPPORTING_DOCUMENT_TYPES.includes(documentType) && ' · Required'}
              </span>
              <input
                type="file"
                accept=".pdf,.png,.jpg,.jpeg,application/pdf,image/png,image/jpeg"
                disabled={isSubmittingReplacements}
                onChange={(event) => {
                  const file = event.target.files?.[0]
                  event.target.value = ''
                  stageReplacementDocument(documentType, file)
                }}
              />
            </label>
          ))}
          {Object.entries(pendingReplacementFiles).length > 0 && <details className="pricing-breakdown">
            <summary>Review replacement files ({Object.keys(pendingReplacementFiles).length})</summary>
            <ul className="customs-upload-list">
              {Object.entries(pendingReplacementFiles).map(([documentType, file]) => (
                <li key={documentType}>
                  <span><strong>{documentType}</strong><small>{file.name} · Ready to submit</small></span>
                  <button type="button" className="view-all" onClick={() => openSupportingFile(file)}>View</button>
                </li>
              ))}
            </ul>
          </details>}
          <button
            type="button"
            className="primary-button"
            disabled={isSubmittingReplacements || !Object.keys(pendingReplacementFiles).length}
            onClick={submitReplacementDocuments}
          >
            {isSubmittingReplacements
              ? `Submitting ${uploadingType || 'replacement'}…`
              : 'Submit replacement documents'}
          </button>
          {uploadingType && <p role="status">Uploading {uploadingType}…</p>}
          {uploadError && <p className="quote-error" role="alert">{uploadError}</p>}
        </section>
      )}
    </details>
    {previewDocument && <CustomsDocumentPreview documentRecord={previewDocument} onClose={() => setPreviewDocument(null)} />}
    </>
  )
}

function QuotationFeedback({ quote }) {
  const [feedback, setFeedback] = useState(null)
  const [rating, setRating] = useState('5')
  const [comment, setComment] = useState('')
  const [error, setError] = useState('')
  const [isLoading, setIsLoading] = useState(true)
  const [isSubmitting, setIsSubmitting] = useState(false)

  useEffect(() => {
    let active = true
    apiRequest(`/api/quotations/${quote.rawId}/feedback`)
      .then((result) => {
        if (active) setFeedback(result.feedback)
      })
      .catch((requestError) => {
        if (active) setError(requestError.message)
      })
      .finally(() => {
        if (active) setIsLoading(false)
      })
    return () => { active = false }
  }, [quote.rawId])

  async function submitFeedback(event) {
    event.preventDefault()
    setError('')
    setIsSubmitting(true)
    try {
      const result = await apiRequest(`/api/quotations/${quote.rawId}/feedback`, {
        method: 'POST',
        body: JSON.stringify({ rating: Number(rating), comment }),
      })
      setFeedback(result.feedback)
      setComment('')
    } catch (submitError) {
      setError(submitError.message)
    } finally {
      setIsSubmitting(false)
    }
  }

  return (
    <section className="quotation-feedback-panel">
      <div className="quotation-feedback-heading">
        <strong>Feedback for {quote.id}</strong>
        <small>Share your experience with this verified quotation.</small>
      </div>
      {error && <p className="quotation-feedback-error" role="alert">{error}</p>}
      {isLoading
        ? <p className="quotation-feedback-loading">Checking feedback…</p>
        : feedback
          ? <div className="quotation-feedback-submitted" role="status">
            <strong>Thank you for your feedback · {feedback.rating} / 5</strong>
            <p>{feedback.comment}</p>
          </div>
          : <form className="quotation-feedback-form" onSubmit={submitFeedback}>
            <label>
              Rating
              <select value={rating} onChange={(event) => setRating(event.target.value)}>
                <option value="5">5 — Excellent</option>
                <option value="4">4 — Good</option>
                <option value="3">3 — Fair</option>
                <option value="2">2 — Needs improvement</option>
                <option value="1">1 — Poor</option>
              </select>
            </label>
            <label>
              Your feedback
              <textarea
                required
                maxLength={2000}
                rows={3}
                value={comment}
                onChange={(event) => setComment(event.target.value)}
                placeholder="Tell us about your experience with this quotation."
              />
            </label>
            <button type="submit" className="secondary-button" disabled={isSubmitting || !comment.trim()}>
              {isSubmitting ? 'Submitting…' : 'Submit quotation feedback'}
            </button>
          </form>}
    </section>
  )
}

function AdminCustomsDocuments() {
  const [documents, setDocuments] = useState([])
  const [previewDocument, setPreviewDocument] = useState(null)
  const [comments, setComments] = useState({})
  const [documentSearch, setDocumentSearch] = useState('')
  const [documentStatusFilter, setDocumentStatusFilter] = useState('ALL')
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [isLoading, setIsLoading] = useState(true)
  const [activeDocumentId, setActiveDocumentId] = useState(null)

  useEffect(() => {
    let active = true
    apiRequest('/api/admin/customs-documents')
      .then((result) => {
        if (active) setDocuments(result.documents)
      })
      .catch((requestError) => {
        if (active) setError(requestError.message)
      })
      .finally(() => {
        if (active) setIsLoading(false)
      })
    return () => { active = false }
  }, [])

  const filteredDocuments = documents.filter((item) => {
    const matchesText = `${item.document_type} ${item.original_filename} ${item.customer_name} ${item.customer_email} ${item.route_id} Q-${item.quotation_id} ${item.status} ${item.admin_comment || ''}`
      .toLowerCase()
      .includes(documentSearch.trim().toLowerCase())
    const matchesStatus = documentStatusFilter === 'ALL'
      || (documentStatusFilter === 'NEEDS_ATTENTION'
        ? ['PENDING', 'REJECTED'].includes(item.status)
        : item.status === documentStatusFilter)
    return matchesText && matchesStatus
  })

  const documentsByQuotation = new Map()
  for (const item of filteredDocuments) {
    const key = `${item.quotation_id}:${item.user_id}`
    if (!documentsByQuotation.has(key)) {
      documentsByQuotation.set(key, {
        quotationId: item.quotation_id,
        userId: item.user_id,
        customerName: item.customer_name,
        customerEmail: item.customer_email,
        routeId: item.route_id,
        documents: [],
      })
    }
    documentsByQuotation.get(key).documents.push(item)
  }

  async function reviewDocument(item, status) {
    setError('')
    setNotice('')
    setActiveDocumentId(item.id)
    try {
      const result = await apiRequest(
        `/api/admin/customs-documents/${item.id}/review`,
        {
          method: 'PATCH',
          body: JSON.stringify({
            status,
            comment: comments[item.id] || '',
          }),
        },
      )
      setDocuments((current) => current.map((documentRecord) =>
        documentRecord.id === item.id ? result.document : documentRecord,
      ))
      setNotice(`${item.document_type} for Q-${String(item.quotation_id).padStart(4, '0')} ${status.toLowerCase()}.`)
    } catch (reviewError) {
      setError(reviewError.message)
    } finally {
      setActiveDocumentId(null)
    }
  }

  return (
    <>
    <article className="panel customs-admin-panel admin-page-panel">
      <div className="panel-heading">
        <div><h2>Supporting document review</h2><p>Review private documents submitted with customer quotations.</p></div>
      </div>
      {error && <p className="quote-error" role="alert">{error}</p>}
      {notice && <p className="account-notice" role="status">{notice}</p>}
      <div className="workflow-search-filters">
        <label>
          Search supporting documents
          <input
            type="search"
            placeholder="Document, filename, customer, route, or quote ID"
            value={documentSearch}
            onChange={(event) => setDocumentSearch(event.target.value)}
          />
        </label>
        <label>
          Filter documents
          <select value={documentStatusFilter} onChange={(event) => setDocumentStatusFilter(event.target.value)}>
            <option value="ALL">All documents</option>
            <option value="NEEDS_ATTENTION">Needs attention</option>
            <option value="PENDING">Pending review</option>
            <option value="APPROVED">Approved</option>
            <option value="REJECTED">Rejected</option>
          </select>
        </label>
      </div>
      {isLoading
        ? <p className="customs-admin-empty">Loading submitted documents…</p>
        : filteredDocuments.length
          ? <div className="customs-admin-quotation-groups">{[...documentsByQuotation.values()].map((group) => (
            <section className="customs-admin-quotation-group" key={`${group.quotationId}:${group.userId}`}>
              <header>
                <strong>Quotation Q-{String(group.quotationId).padStart(4, '0')} · {group.customerName}</strong>
                <small>{group.customerEmail} · Route {group.routeId}</small>
              </header>
              <div className="customs-admin-list">{group.documents.map((item) => (
                <section className="customs-admin-document" key={item.id}>
                  <div className="customs-admin-document-heading">
                    <div>
                      <strong>{item.document_type}</strong>
                      <small>Uploaded {new Date(`${item.uploaded_at.replace(' ', 'T')}Z`).toLocaleString()}</small>
                    </div>
                    <span className={`customs-upload-status customs-upload-status-${item.status.toLowerCase()}`}>{formatDocumentStatus(item.status)}</span>
                  </div>
                  <div className="customs-admin-file">
                    <span>{item.original_filename} · {(item.file_size / (1024 * 1024)).toFixed(2)} MB</span>
                    <button type="button" className="secondary-button" onClick={() => setPreviewDocument(item)}>View document</button>
                  </div>
                  {item.admin_comment && <p className="customer-admin-message">Review note: {item.admin_comment}</p>}
                  {item.status === 'PENDING' && <>
                    <label className="customs-review-comment">
                      Review note
                      <textarea
                        value={comments[item.id] || ''}
                        maxLength={1000}
                        placeholder="Required when rejecting; optional when approving."
                        onChange={(event) => setComments((current) => ({ ...current, [item.id]: event.target.value }))}
                      />
                    </label>
                    <div className="customs-review-actions">
                      <button type="button" className="secondary-button" disabled={activeDocumentId === item.id || !(comments[item.id] || '').trim()} onClick={() => reviewDocument(item, 'REJECTED')}>Reject document</button>
                      <button type="button" className="primary-button" disabled={activeDocumentId === item.id} onClick={() => reviewDocument(item, 'APPROVED')}>Approve document</button>
                    </div>
                  </>}
                </section>
              ))}</div>
            </section>
          ))}</div>
          : <p className="customs-admin-empty">{documents.length ? 'No documents match the current search and filter.' : 'No supporting documents have been uploaded for review.'}</p>}
    </article>
    {previewDocument && <CustomsDocumentPreview documentRecord={previewDocument} onClose={() => setPreviewDocument(null)} />}
    </>
  )
}

function Icon({ name, size = 18 }) {
  const paths = {
    grid: 'M3 3h7v7H3zM14 3h7v7h-7zM14 14h7v7h-7zM3 14h7v7H3z',
    file: 'M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8zM14 2v6h6M8 13h8M8 17h8',
    download: 'M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4M7 10l5 5 5-5M12 15V3',
    ship: 'M3 17h18l-2.2 4H5.2L3 17ZM5 17V9l7-5 7 5v8M9 10h.01M15 10h.01M2 21c1.4 1 2.8 1 4.2 0 1.4 1 2.8 1 4.2 0 1.4 1 2.8 1 4.2 0 1.4 1 2.8 1 4.2 0 1.4 1 2.8 1 4.2 0',
    cloud: 'M17.5 19H9a7 7 0 1 1 6.7-9A5 5 0 1 1 17.5 19Z',
    users: 'M16 21v-2a4 4 0 0 0-4-4H8a4 4 0 0 0-4 4v2M10 11a4 4 0 1 0 0-8 4 4 0 0 0 0 8ZM20 8v6M23 11h-6',
    settings: 'M12 8a4 4 0 1 0 0 8 4 4 0 0 0 0-8ZM19.4 15a1.7 1.7 0 0 0 .3 1.9l.1.1-1.6 2.8-.2-.1a1.7 1.7 0 0 0-1.9.3l-.2.1h-3.2l-.1-.2a1.7 1.7 0 0 0-1.7-1l-.2.1-2.8-1.6.1-.2a1.7 1.7 0 0 0-.3-1.9l-.1-.2v-3.2l.2-.1a1.7 1.7 0 0 0 1-1.7l-.1-.2 1.6-2.8.2.1a1.7 1.7 0 0 0 1.9-.3l.2-.1h3.2l.1.2a1.7 1.7 0 0 0 1.7 1l.2-.1 2.8 1.6-.1.2a1.7 1.7 0 0 0 .3 1.9l.1.2v3.2z',
    search: 'm20 20-4.4-4.4M18 10.5a7.5 7.5 0 1 1-15 0 7.5 7.5 0 0 1 15 0Z',
    bell: 'M18 8a6 6 0 0 0-12 0c0 7-3 7-3 9h18c0-2-3-2-3-9M10 21h4',
    arrow: 'M5 12h14M13 6l6 6-6 6',
    chevron: 'm9 18 6-6-6-6',
    eye: 'M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12ZM12 9a3 3 0 1 0 0 6 3 3 0 0 0 0-6Z',
    eyeOff: 'm3 3 18 18M10.6 10.6a2 2 0 0 0 2.8 2.8M9.9 5.2A10.7 10.7 0 0 1 12 5c6.5 0 10 7 10 7a14 14 0 0 1-3 3.8M6.2 6.2C3.5 8 2 12 2 12s3.5 7 10 7a10.5 10.5 0 0 0 3.1-.5',
    plus: 'M12 5v14M5 12h14',
    close: 'M18 6 6 18M6 6l12 12',
    check: 'm5 12 4 4L19 6',
    clock: 'M12 8v4l3 2M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0Z',
    mail: 'M4 5h16a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V7a2 2 0 0 1 2-2Zm18 2-10 7L2 7',
    logout: 'M10 17l5-5-5-5M15 12H3M12 3h7a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2h-7',
    trash: 'M3 6h18M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6m3 0V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2M10 11v6M14 11v6',
    compass: 'M12 22a10 10 0 1 0 0-20 10 10 0 0 0 0 20Zm4.24-14.24-2.83 7.07-7.07 2.83 2.83-7.07 7.07-2.83Z',
    refresh: 'M20 7v5h-5M4 17v-5h5m10.5-2A7.5 7.5 0 0 0 6.2 6.2L4 8m16 8-2.2 1.8A7.5 7.5 0 0 1 4.5 14',
  }

  return (
    <svg aria-hidden="true" width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round">
      <path d={paths[name]} />
    </svg>
  )
}

function Brand({ inverse = false }) {
  return (
    <div className={`brand${inverse ? ' brand-inverse' : ''}`}>
      <span className="brand-mark" aria-hidden="true"><Icon name="ship" size={21} /></span>
      <span className="brand-name">AMFO<span>.</span></span>
    </div>
  )
}

function NotificationBell() {
  const [notifications, setNotifications] = useState([])
  const [isOpen, setIsOpen] = useState(false)
  const [isLoading, setIsLoading] = useState(true)
  const [error, setError] = useState('')
  const unreadCount = notifications.filter((notification) => !notification.read_at).length

  const loadNotifications = useCallback(async () => {
    try {
      const result = await apiRequest('/api/notifications')
      setNotifications(result.notifications)
      setError('')
    } catch (requestError) {
      setError(requestError.message)
    } finally {
      setIsLoading(false)
    }
  }, [])

  useEffect(() => {
    const initialLoad = window.setTimeout(loadNotifications, 0)
    const timer = window.setInterval(loadNotifications, 10000)
    return () => {
      window.clearTimeout(initialLoad)
      window.clearInterval(timer)
    }
  }, [loadNotifications])

  async function markAsRead(notificationId) {
    setError('')
    try {
      await apiRequest(`/api/notifications/${notificationId}/read`, { method: 'PATCH' })
      setNotifications((current) => current.map((notification) => (
        notification.id === notificationId
          ? { ...notification, read_at: new Date().toISOString() }
          : notification
      )))
    } catch (requestError) {
      setError(requestError.message)
    }
  }

  async function markAllAsRead() {
    setError('')
    try {
      await apiRequest('/api/notifications/read-all', { method: 'PATCH' })
      setNotifications((current) => current.map((notification) => (
        notification.read_at
          ? notification
          : { ...notification, read_at: new Date().toISOString() }
      )))
    } catch (requestError) {
      setError(requestError.message)
    }
  }

  function formatNotificationDate(value) {
    const date = new Date(`${value.replace(' ', 'T')}Z`)
    return Number.isNaN(date.getTime())
      ? value
      : date.toLocaleString([], { dateStyle: 'medium', timeStyle: 'short' })
  }

  return (
    <div className="notification-area">
      <button
        className="icon-button notification-button"
        type="button"
        aria-label={`Notifications${unreadCount ? `, ${unreadCount} unread` : ''}`}
        aria-expanded={isOpen}
        aria-haspopup="dialog"
        onClick={() => {
          const opening = !isOpen
          setIsOpen(opening)
          if (opening) loadNotifications()
        }}
      >
        <Icon name="bell" size={19} />
        {unreadCount > 0 && <span className="notification-count">{unreadCount > 99 ? '99+' : unreadCount}</span>}
      </button>
      {isOpen && <section className="notification-popover" role="dialog" aria-label="Notifications">
        <header className="notification-heading">
          <div><strong>Notifications</strong><small>{unreadCount ? `${unreadCount} unread` : 'You’re all caught up'}</small></div>
          <div className="notification-heading-actions">
            {unreadCount > 0 && <button type="button" onClick={markAllAsRead}>Mark all read</button>}
            <button type="button" className="notification-close" aria-label="Close notifications" onClick={() => setIsOpen(false)}>
              <Icon name="close" size={15} />
            </button>
          </div>
        </header>
        {error && <p className="notification-error" role="alert">{error}</p>}
        {isLoading
          ? <p className="notification-empty">Loading notifications…</p>
          : notifications.length
            ? <div className="notification-list">{notifications.map((notification) => (
              <article
                className={`notification-item${notification.read_at ? '' : ' unread'}`}
                key={notification.id}
              >
                <span className={`notification-kind kind-${notification.kind}`}><Icon name={notification.kind === 'pricing' ? 'settings' : notification.kind === 'shipment' ? 'ship' : 'file'} size={15} /></span>
                <div className="notification-copy">
                  <strong>{notification.title}</strong>
                  <p>{notification.message}</p>
                  <time>{formatNotificationDate(notification.created_at)}</time>
                </div>
                {!notification.read_at && <button
                  className="notification-mark-read"
                  type="button"
                  aria-label={`Mark ${notification.title} as read`}
                  onClick={() => markAsRead(notification.id)}
                >Mark read</button>}
              </article>
            ))}</div>
            : <p className="notification-empty">Updates about quotations and pricing will appear here.</p>}
      </section>}
    </div>
  )
}

function SupportPage() {
  return (
    <section className="support-page">
      <div className="form-kicker">AMFO CUSTOMER CARE</div>
      <h1>How can we help?</h1>
      <p>Contact our support team for help with your account, quotations, route pricing, or shipment updates.</p>
      <article className="support-contact-card">
        <span className="support-contact-icon"><Icon name="mail" size={22} /></span>
        <div><span className="customer-card-label">EMAIL SUPPORT</span><strong>{SUPPORT_EMAIL}</strong><small>Include your account email and quotation ID if relevant.</small></div>
        <a className="primary-button" href={`mailto:${SUPPORT_EMAIL}?subject=${encodeURIComponent('AMFO customer support')}`}>Email support <Icon name="arrow" size={15} /></a>
      </article>
      <p className="support-response-note">Please do not include passwords or payment details in your message.</p>
    </section>
  )
}

function FeedbackPage() {
  const [rating, setRating] = useState('5')
  const [comment, setComment] = useState('')
  const [feedback, setFeedback] = useState([])
  const [isLoading, setIsLoading] = useState(true)
  const [isSubmitting, setIsSubmitting] = useState(false)
  const [error, setError] = useState('')
  const [loadError, setLoadError] = useState('')
  const [notice, setNotice] = useState('')

  useEffect(() => {
    let active = true
    apiRequest('/api/feedback/me')
      .then((result) => {
        if (!active) return
        setLoadError('')
        setFeedback(result.feedback)
      })
      .catch((loadError) => {
        if (active) setLoadError(loadError.message)
      })
      .finally(() => {
        if (active) setIsLoading(false)
      })
    return () => {
      active = false
    }
  }, [])

  async function submitFeedback(event) {
    event.preventDefault()
    setError('')
    setNotice('')
    setIsSubmitting(true)
    try {
      const result = await apiRequest('/api/feedback', {
        method: 'POST',
        body: JSON.stringify({ rating: Number(rating), comment }),
      })
      setFeedback((current) => [result.feedback, ...current])
      setComment('')
      setNotice('Thank you. Your feedback has been submitted.')
    } catch (submitError) {
      setError(submitError.message)
    } finally {
      setIsSubmitting(false)
    }
  }

  return (
    <section className="support-page feedback-page">
      <div className="form-kicker">HELP US IMPROVE</div>
      <h1>Stakeholder feedback</h1>
      <p>Share your experience with AMFO. Administrators can review feedback to improve the platform.</p>
      <form className="feedback-form" onSubmit={submitFeedback}>
        <label htmlFor="feedback-rating">Your rating</label>
        <select
          id="feedback-rating"
          value={rating}
          onChange={(event) => setRating(event.target.value)}
        >
          <option value="5">5 — Excellent</option>
          <option value="4">4 — Good</option>
          <option value="3">3 — Fair</option>
          <option value="2">2 — Needs improvement</option>
          <option value="1">1 — Poor</option>
        </select>
        <label htmlFor="feedback-comment">Comments</label>
        <textarea
          id="feedback-comment"
          required
          maxLength="2000"
          rows="5"
          value={comment}
          onChange={(event) => setComment(event.target.value)}
          placeholder="Tell us what went well or what we could improve."
        />
        {(error || loadError) && <p className="route-error" role="alert">{error || loadError}</p>}
        {notice && <p className="account-notice" role="status">{notice}</p>}
        <button className="primary-button" type="submit" disabled={isSubmitting || !comment.trim()}>
          {isSubmitting ? 'Submitting…' : 'Submit feedback'}
        </button>
      </form>
      <div className="feedback-history">
        <h2>Your feedback</h2>
        {isLoading
          ? <p className="customer-empty">Loading feedback…</p>
          : feedback.length
            ? feedback.map((item) => (
              <article className="feedback-entry" key={item.id}>
                <div><strong>{item.rating} / 5</strong><time>{item.created_at}</time></div>
                <p>{item.comment}</p>
              </article>
            ))
            : loadError
              ? <p className="customer-empty">Your feedback could not be loaded.</p>
              : <p className="customer-empty">You have not submitted feedback yet.</p>}
      </div>
    </section>
  )
}

function CaptchaField({
  challenge,
  answer,
  error,
  isLoading,
  onAnswerChange,
  onRefresh,
  idPrefix,
}) {
  const inputId = `${idPrefix}-captcha-answer`
  return (
    <fieldset className="captcha-field">
      <legend>CAPTCHA security check</legend>
      <div className="captcha-question-row">
        <strong>{challenge?.question || (isLoading ? 'Loading challenge…' : 'Challenge unavailable')}</strong>
        <button type="button" onClick={onRefresh} disabled={isLoading}>New question</button>
      </div>
      <label htmlFor={inputId}>Your answer</label>
      <input
        id={inputId}
        type="text"
        inputMode="numeric"
        autoComplete="off"
        maxLength="10"
        placeholder="Enter the answer"
        value={answer}
        onChange={(event) => onAnswerChange(event.target.value)}
        disabled={!challenge || isLoading}
        required
      />
      {error && <small className="captcha-error" role="alert">{error}</small>}
    </fieldset>
  )
}

function Login({ onLogin, initialError, successMessage }) {
  const [accountMode, setAccountMode] = useState('login')
  const [email, setEmail] = useState('')
  const [fullName, setFullName] = useState('')
  const [profile, setProfile] = useState({
    pronouns: '',
    organization: '',
    phone: '',
    country: '',
    state: '',
    address: '',
    pincode: '',
  })
  const [password, setPassword] = useState('')
  const [captcha, setCaptcha] = useState(null)
  const [captchaAnswer, setCaptchaAnswer] = useState('')
  const [captchaError, setCaptchaError] = useState('')
  const [isLoadingCaptcha, setIsLoadingCaptcha] = useState(true)
  const [showPassword, setShowPassword] = useState(false)
  const [message, setMessage] = useState(initialError || '')
  const [isSubmitting, setIsSubmitting] = useState(false)

  async function refreshCaptcha() {
    setCaptcha(null)
    setCaptchaAnswer('')
    setCaptchaError('')
    setIsLoadingCaptcha(true)
    try {
      setCaptcha(await requestCaptchaChallenge())
    } catch (error) {
      setCaptchaError(error.message)
    } finally {
      setIsLoadingCaptcha(false)
    }
  }

  useEffect(() => {
    let active = true
    requestCaptchaChallenge()
      .then((challenge) => { if (active) setCaptcha(challenge) })
      .catch((error) => { if (active) setCaptchaError(error.message) })
      .finally(() => { if (active) setIsLoadingCaptcha(false) })
    return () => { active = false }
  }, [])

  const isLogin = accountMode === 'login'
  const isRegister = accountMode === 'register'
  const isForgot = accountMode === 'forgot'
  const showEmail = isLogin || isRegister

  async function handleSubmit(event) {
    event.preventDefault()
    const needsCaptcha = isLogin || isRegister

    if (!email.trim()) {
      setMessage('Enter your email address.')
      return
    }
    if (accountMode === 'register' && !fullName.trim()) {
      setMessage('Enter your name.')
      return
    }
    if (isRegister && password.length < 12) {
      setMessage('Choose a password with at least 12 characters.')
      return
    }
    if (isLogin && !password) {
      setMessage('Enter your password to continue.')
      return
    }
    if (needsCaptcha && (!captcha || !captchaAnswer.trim())) {
      setMessage('Complete the CAPTCHA challenge to continue.')
      return
    }

    setIsSubmitting(true)
    setMessage('')
    try {
      const registering = isRegister
      const result = await apiRequest(registering ? '/api/auth/register' : '/api/auth/login', {
        method: 'POST',
        body: JSON.stringify(registering
          ? {
              full_name: fullName.trim(),
              email: email.trim(),
              password,
              ...profile,
              captcha_challenge_id: captcha.challenge_id,
              captcha_answer: captchaAnswer.trim(),
            }
          : {
              email: email.trim(),
              password,
              captcha_challenge_id: captcha.challenge_id,
              captcha_answer: captchaAnswer.trim(),
            }),
      })
      onLogin(
        result.user,
        registering
            ? 'Account created successfully. You are now signed in.'
            : 'Signed in successfully.',
      )
    } catch (error) {
      setMessage(error.status === 401 ? 'Invalid email or password.' : error.message)
    } finally {
      setIsSubmitting(false)
      if (needsCaptcha) refreshCaptcha()
    }
  }

  function switchAccountMode() {
    setAccountMode(isLogin ? 'register' : 'login')
    setPassword('')
    setMessage('')
  }

  return (
    <main className="login-page">
      <section className="login-story" aria-label="AMFO platform">
        <div className="story-grid" aria-hidden="true" />
        <div className="story-glow" aria-hidden="true" />
        <header className="login-brand"><Brand inverse /></header>
        <div className="story-copy">
          <div className="eyebrow"><span className="live-dot" /> THE FUTURE OF FREIGHT</div>
          <h1>Move your<br />business <em>forward.</em></h1>
          <p>One clear view of every route, every quote, and every opportunity across your ocean freight network.</p>
        </div>
        <div className="ocean-graphic" aria-hidden="true">
          <div className="ocean-orbit orbit-one" />
          <div className="ocean-orbit orbit-two" />
          <div className="ocean-orbit orbit-three" />
          <div className="ocean-route"><span /><span /><span /></div>
          <div className="ocean-pin pin-start"><i /></div>
          <div className="ocean-pin pin-end"><i /></div>
          <div className="ocean-caption"><span>CHENNAI</span><span>ROTTERDAM</span></div>
          <div className="ocean-coordinate">13° 04′ N&nbsp; / &nbsp;80° 17′ E</div>
        </div>
        <footer className="story-footer"><span>BUILT FOR WHAT'S NEXT</span><span>GLOBAL REACH. LOCAL INTELLIGENCE.</span></footer>
      </section>

      <section className="login-panel">
        <div className="login-topnote">
          <span>{isForgot ? 'Return to your account' : isLogin ? 'New to AMFO?' : 'Already a member?'}</span>
          <button
            className="signup-switch"
            type="button"
            onClick={() => {
              if (isForgot) {
                setAccountMode('login')
                setMessage('')
              } else {
                switchAccountMode()
              }
            }}
          >
            {isForgot ? 'Sign in' : isLogin ? 'Create account' : 'Sign in'}
          </button>
        </div>
        <div className="login-form-wrap">
          {successMessage && <p className="auth-success-message" role="status">{successMessage}</p>}
          {isForgot
            ? <ForgotPassword
              email={email}
              onBackToLogin={() => {
                setAccountMode('login')
                setMessage('')
              }}
            />
            : <>
          <div className="login-form-kicker-row">
            <div className="form-kicker">{isRegister ? 'GET STARTED' : 'WELCOME BACK'}</div>
            <span className="secure-label"><span /> SECURE PORTAL</span>
          </div>
          <h2>{isRegister ? 'Create your account' : 'Sign in to AMFO'}</h2>
          <p className="login-subtitle">{isRegister
            ? 'Create an account to explore routes and request freight quotes.'
            : 'Your freight operations, all in one place.'}</p>
          <form className="login-form" onSubmit={handleSubmit} noValidate>
            {isRegister && <>
              <label htmlFor="full-name">Full name</label>
              <div className="input-wrap"><input id="full-name" autoComplete="name" placeholder="Your name" value={fullName} onChange={(event) => { setFullName(event.target.value); setMessage('') }} /></div>
              <label htmlFor="signup-pronouns">Pronouns (optional)</label>
              <select id="signup-pronouns" className="account-pronouns" value={profile.pronouns} onChange={(event) => setProfile((current) => ({ ...current, pronouns: event.target.value }))}>
                <option value="">Select pronouns</option>
                <option value="He/Him">He/Him</option>
                <option value="She/Her">She/Her</option>
                <option value="They/Them">They/Them</option>
                <option value="Prefer not to say">Prefer not to say</option>
              </select>
              <div className="account-grid">
                <div><label htmlFor="organization">Organization</label><div className="input-wrap"><input id="organization" autoComplete="organization" placeholder="Company or organization" value={profile.organization} onChange={(event) => setProfile((current) => ({ ...current, organization: event.target.value }))} /></div></div>
                <div><label htmlFor="phone">Phone</label><div className="input-wrap"><input id="phone" type="tel" autoComplete="tel" placeholder="+14155550123" value={profile.phone} onChange={(event) => setProfile((current) => ({ ...current, phone: event.target.value }))} /></div></div>
                <div><label htmlFor="country">Country</label><div className="input-wrap"><input id="country" autoComplete="country-name" placeholder="Country" value={profile.country} onChange={(event) => setProfile((current) => ({ ...current, country: event.target.value }))} /></div></div>
                <div><label htmlFor="state">State / province</label><div className="input-wrap"><input id="state" autoComplete="address-level1" placeholder="State or province" value={profile.state} onChange={(event) => setProfile((current) => ({ ...current, state: event.target.value }))} /></div></div>
                <div><label htmlFor="pincode">Postal / ZIP code</label><div className="input-wrap"><input id="pincode" autoComplete="postal-code" placeholder="Postal code" value={profile.pincode} onChange={(event) => setProfile((current) => ({ ...current, pincode: event.target.value }))} /></div></div>
              </div>
              <label htmlFor="address">Address</label>
              <div className="input-wrap"><input id="address" autoComplete="street-address" placeholder="Street address" value={profile.address} onChange={(event) => setProfile((current) => ({ ...current, address: event.target.value }))} /></div>
            </>}
            {showEmail && <>
              <label htmlFor="email">Work email</label>
              <div className="input-wrap">
                <input id="email" type="email" autoComplete="email" placeholder="you@company.com" value={email} onChange={(event) => { setEmail(event.target.value); setMessage('') }} />
              </div>
            </>}
            {(isLogin || isRegister) && <>
              {isLogin
                ? <div className="password-label">
                  <label htmlFor="password">Password</label>
                  <button className="text-button" type="button" onClick={() => { setAccountMode('forgot'); setPassword(''); setMessage('') }}>Forgot password?</button>
                </div>
                : <label htmlFor="password">Password (at least 12 characters)</label>}
              <div className="input-wrap password-wrap">
                <input id="password" type={showPassword ? 'text' : 'password'} autoComplete={isRegister ? 'new-password' : 'current-password'} placeholder="Enter your password" value={password} onChange={(event) => { setPassword(event.target.value); setMessage('') }} />
                <button className="show-password" type="button" aria-label={showPassword ? 'Hide password' : 'Show password'} onClick={() => setShowPassword((current) => !current)}><Icon name={showPassword ? 'eyeOff' : 'eye'} size={18} /></button>
              </div>
            </>}
            {(isLogin || isRegister) && <CaptchaField
              idPrefix={accountMode}
              challenge={captcha}
              answer={captchaAnswer}
              error={captchaError}
              isLoading={isLoadingCaptcha}
              onAnswerChange={setCaptchaAnswer}
              onRefresh={refreshCaptcha}
            />}
            {message && <p className="form-message" role="status">{message}</p>}
            {isLogin && <p className="session-note">For security, sign-in expires after 12 hours.</p>}
            <button className="sign-in-button" type="submit" disabled={isSubmitting || !captcha}>
              {isSubmitting
                ? isRegister ? 'Creating account…' : 'Signing in…'
                : isRegister ? 'Create account' : 'Sign in'}
              <Icon name="arrow" size={18} />
            </button>
          </form>
          {(isLogin || isRegister) && <div className="demo-notice"><span className="notice-icon"><Icon name="check" size={14} /></span><span><strong>Account access</strong> — the same sign-in works for customer and administrator accounts.</span></div>}
            </>}
        </div>
        <footer className="login-legal"><span>© 2026 AMFO</span><span>Privacy</span><span>Terms</span><a className="help-link" href={`mailto:${SUPPORT_EMAIL}?subject=${encodeURIComponent('AMFO customer support')}`}>Need help? Contact customer support</a></footer>
      </section>
    </main>
  )
}

function AdminCargoVerifications() {
  const [requests, setRequests] = useState([])
  const [reviewForms, setReviewForms] = useState({})
  const [cargoSearch, setCargoSearch] = useState('')
  const [cargoStatusFilter, setCargoStatusFilter] = useState('ALL')
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [isLoading, setIsLoading] = useState(true)
  const [activeRequestId, setActiveRequestId] = useState(null)

  useEffect(() => {
    let active = true
    apiRequest('/api/admin/cargo-verifications')
      .then((result) => {
        if (active) setRequests(result.verification_requests)
      })
      .catch((requestError) => {
        if (active) setError(requestError.message)
      })
      .finally(() => {
        if (active) setIsLoading(false)
      })
    return () => { active = false }
  }, [])

  const filteredRequests = requests.filter((request) => {
    const matchesText = `${request.cargo_name} ${request.customer_name || ''} ${request.customer_email || ''} ${request.workflow_status} ${request.classification_status} ${request.details || ''} ${request.reason || ''} ${request.admin_comment || ''}`
      .toLowerCase()
      .includes(cargoSearch.trim().toLowerCase())
    const needsAttention = ['AWAITING_ADMIN_REVIEW', 'MORE_INFORMATION_REQUIRED'].includes(request.workflow_status)
    const matchesStatus = cargoStatusFilter === 'ALL'
      || (cargoStatusFilter === 'NEEDS_ATTENTION'
        ? needsAttention
        : request.workflow_status === cargoStatusFilter)
    return matchesText && matchesStatus
  })

  function updateReviewForm(requestId, field, value) {
    setReviewForms((current) => ({
      ...current,
      [requestId]: {
        classification_status: 'ALLOWED',
        restriction_type: '',
        reason: '',
        comment: '',
        ...current[requestId],
        [field]: value,
      },
    }))
  }

  async function reviewRequest(request, action) {
    const form = reviewForms[request.id] || {}
    setError('')
    setNotice('')
    setActiveRequestId(request.id)
    try {
      const result = await apiRequest(`/api/admin/cargo-verifications/${request.id}`, {
        method: 'PATCH',
        body: JSON.stringify({
          action,
          classification_status: action === 'APPROVE'
            ? 'ALLOWED'
            : action === 'REJECT' && form.classification_status === 'RESTRICTED'
              ? 'RESTRICTED'
              : null,
          restriction_type: form.restriction_type || null,
          reason: form.reason || null,
          comment: form.comment || '',
        }),
      })
      const updatedRequest = result.verification_request
      setRequests((current) => current.map((item) =>
        item.id === updatedRequest.id ? updatedRequest : item,
      ))
      setNotice(`${updatedRequest.cargo_name} ${action === 'APPROVE' ? 'approved' : action === 'REJECT' ? 'rejected' : 'returned for more information'}.`)
    } catch (reviewError) {
      setError(reviewError.message)
    } finally {
      setActiveRequestId(null)
    }
  }

  return (
    <article className="panel customs-admin-panel admin-page-panel">
      <div className="panel-heading">
        <div><h2>Cargo verification</h2><p>Review submitted cargo names, document the applicable regulations, and record each decision.</p></div>
      </div>
      {error && <p className="quote-error" role="alert">{error}</p>}
      {notice && <p className="account-notice" role="status">{notice}</p>}
      <div className="workflow-search-filters">
        <label>
          Search cargo verification
          <input
            type="search"
            placeholder="Cargo, customer, or review status"
            value={cargoSearch}
            onChange={(event) => setCargoSearch(event.target.value)}
          />
        </label>
        <label>
          Filter requests
          <select value={cargoStatusFilter} onChange={(event) => setCargoStatusFilter(event.target.value)}>
            <option value="ALL">All requests</option>
            <option value="NEEDS_ATTENTION">Needs attention</option>
            <option value="AWAITING_ADMIN_REVIEW">Awaiting admin review</option>
            <option value="MORE_INFORMATION_REQUIRED">More information required</option>
            <option value="APPROVED">Approved</option>
            <option value="REJECTED">Rejected</option>
          </select>
        </label>
      </div>
      {isLoading
        ? <p className="customs-admin-empty">Loading cargo verification requests…</p>
        : filteredRequests.length
          ? <div className="cargo-verification-list">
            {filteredRequests.map((request) => {
              const form = reviewForms[request.id] || {}
              const awaitingReview = request.workflow_status === 'AWAITING_ADMIN_REVIEW'
              const awaitingCustomer = request.workflow_status === 'MORE_INFORMATION_REQUIRED'
              return (
                <section className={`cargo-verification-item${awaitingReview || awaitingCustomer ? ' cargo-verification-needs-attention' : ''}`} key={request.id}>
                  <header>
                    <strong>{request.cargo_name}</strong>
                    <span>{request.workflow_status.replaceAll('_', ' ')} · {request.classification_status}</span>
                  </header>
                  {awaitingReview && <small className="workflow-attention-label">Needs admin review</small>}
                  {awaitingCustomer && <small className="workflow-attention-label">Customer action needed</small>}
                  <p>{request.customer_name || request.customer_email} · {request.customer_email}</p>
                  {request.details && <p><strong>Submitted details:</strong> {request.details}</p>}
                  {request.admin_comment && <p><strong>Previous review note:</strong> {request.admin_comment}</p>}
                  {awaitingReview && <>
                    <label>
                      Classification on rejection
                      <select
                        value={form.classification_status || 'ALLOWED'}
                        onChange={(event) => updateReviewForm(request.id, 'classification_status', event.target.value)}
                      >
                        <option value="ALLOWED">Not restricted / unknown</option>
                        <option value="RESTRICTED">Restricted</option>
                      </select>
                    </label>
                    <label>
                      Restriction type
                      <input
                        maxLength={120}
                        value={form.restriction_type || ''}
                        placeholder="e.g. Dangerous Goods"
                        onChange={(event) => updateReviewForm(request.id, 'restriction_type', event.target.value)}
                      />
                    </label>
                    <label>
                      Applicable regulations and review reason
                      <textarea
                        maxLength={2000}
                        rows={3}
                        value={form.reason || ''}
                        placeholder="Record the regulation check and cargo classification basis."
                        onChange={(event) => updateReviewForm(request.id, 'reason', event.target.value)}
                      />
                    </label>
                    <label>
                      Decision note / information needed
                      <textarea
                        maxLength={2000}
                        rows={2}
                        value={form.comment || ''}
                        placeholder="Required for rejection or more-information requests."
                        onChange={(event) => updateReviewForm(request.id, 'comment', event.target.value)}
                      />
                    </label>
                    <div className="customs-review-actions">
                      <button type="button" className="secondary-button" disabled={activeRequestId === request.id} onClick={() => reviewRequest(request, 'REQUEST_MORE_INFORMATION')}>Request more information</button>
                      <button type="button" className="primary-button" disabled={activeRequestId === request.id || !form.restriction_type?.trim() || !form.reason?.trim()} onClick={() => reviewRequest(request, 'APPROVE')}>Approve as allowed</button>
                      <button
                        type="button"
                        className="delete-user-btn"
                        disabled={activeRequestId === request.id
                          || !(form.comment || '').trim()
                          || (form.classification_status === 'RESTRICTED'
                            && !(form.restriction_type || '').trim())
                          || (form.classification_status === 'RESTRICTED'
                            && !(form.reason || '').trim())}
                        onClick={() => reviewRequest(request, 'REJECT')}
                      >
                        Reject request
                      </button>
                    </div>
                  </>}
                  <details>
                    <summary>Review history ({request.history.length})</summary>
                    <ol>
                      {request.history.map((entry) => (
                        <li key={entry.id}>
                          <strong>{entry.action.replaceAll('_', ' ')}</strong> · {entry.workflow_status.replaceAll('_', ' ')} · {entry.classification_status}
                          <small>{new Date(`${entry.created_at.replace(' ', 'T')}Z`).toLocaleString()}</small>
                          {entry.comment && <p>{entry.comment}</p>}
                          {entry.reason && <p>{entry.reason}</p>}
                        </li>
                      ))}
                    </ol>
                  </details>
                </section>
              )
            })}
          </div>
          : <p className="customs-admin-empty">{requests.length ? 'No cargo requests match the current search and filter.' : 'No cargo verification requests have been submitted.'}</p>}
    </article>
  )
}

function QuotationDialog({ routes, customers = null, defaultRouteId = '', inline = false, onClose, onSubmit }) {
  const [form, setForm] = useState({
    customer_user_id: '',
    route_id: defaultRouteId,
    cargo_type: '',
    cargo_source: 'catalog',
    cargo_verification_id: '',
    hs_code: '',
    containers: '1',
  })
  const [formError, setFormError] = useState('')
  const [isSubmitting, setIsSubmitting] = useState(false)
  const [isReviewingSubmission, setIsReviewingSubmission] = useState(false)
  const [supportingFiles, setSupportingFiles] = useState({})
  const [cargoMode, setCargoMode] = useState('catalog')
  const [cargoCatalog, setCargoCatalog] = useState([])
  const [manualCargoCatalog, setManualCargoCatalog] = useState([])
  const [cargoRequests, setCargoRequests] = useState([])
  const [cargoRequestQuery, setCargoRequestQuery] = useState('')
  const [isLoadingCargo, setIsLoadingCargo] = useState(true)
  const [cargoError, setCargoError] = useState('')
  const [cargoNotice, setCargoNotice] = useState('')
  const [manualCargoName, setManualCargoName] = useState('')
  const [manualCargoDetails, setManualCargoDetails] = useState('')
  const [editingManualRequestId, setEditingManualRequestId] = useState(null)
  const [activeCargoRequest, setActiveCargoRequest] = useState(false)
  const selectedRoute = routes.find((route) => route.route_id === form.route_id)
  const cargoRequestsPath = customers && form.customer_user_id
    ? `/api/cargo-verifications?customer_user_id=${encodeURIComponent(form.customer_user_id)}`
    : '/api/cargo-verifications'

  useEffect(() => {
    let active = true
    Promise.all([
      apiRequest('/api/cargo-types'),
      apiRequest(cargoRequestsPath),
    ]).then(([catalogResult, requestResult]) => {
      if (!active) return
      setCargoCatalog(catalogResult.cargo_types)
      setManualCargoCatalog(catalogResult.manual_cargo_types)
      setCargoRequests(requestResult.verification_requests)
      setCargoError('')
    }).catch((error) => {
      if (active) setCargoError(error.message)
    }).finally(() => {
      if (active) setIsLoadingCargo(false)
    })
    return () => { active = false }
  }, [cargoRequestsPath])

  const selectedCatalogCargo = cargoCatalog.find(
    (cargo) => cargo.cargo_name === form.cargo_type,
  )
  const selectedManualCargo = manualCargoCatalog.find(
    (cargo) => cargo.cargo_name === form.cargo_type,
  )
  const selectedCargo = cargoMode === 'catalog'
    ? selectedCatalogCargo
    : selectedManualCargo
  const canSubmitCargo = cargoMode === 'catalog'
    ? Boolean(selectedCatalogCargo && selectedCatalogCargo.status !== 'RESTRICTED')
    : Boolean(
      selectedManualCargo?.workflow_status === 'APPROVED' &&
      selectedManualCargo.classification_status === 'ALLOWED',
    )
  const filteredCargoRequests = cargoRequests.filter((request) => (
    `${request.cargo_name} ${request.workflow_status} ${request.classification_status} ${request.details || ''} ${request.reason || ''} ${request.admin_comment || ''}`
      .toLowerCase()
      .includes(cargoRequestQuery.trim().toLowerCase())
  ))

  async function handleSubmit(event) {
    event.preventDefault()
    if (!selectedCargo || !canSubmitCargo) {
      setFormError(cargoMode === 'catalog'
        ? 'Select cargo that is eligible for quotation.'
        : 'Select a manually entered cargo item that has been approved as ALLOWED.')
      return
    }
    const missingRequiredDocuments = REQUIRED_SUPPORTING_DOCUMENT_TYPES.filter(
      (documentType) => !supportingFiles[documentType],
    )
    if (missingRequiredDocuments.length) {
      setFormError(`Upload the required ${missingRequiredDocuments.join(' and ')} before submitting.`)
      return
    }
    if (!form.route_id || Number(form.containers) < 1) {
      setFormError('Choose a route and enter the container details.')
      return
    }
    if (customers && !form.customer_user_id) {
      setFormError('Select a customer account.')
      return
    }
    if (selectedRoute?.pricing_status === 'not_found') {
      setFormError('Pricing data is unavailable for the selected route.')
      return
    }
    if (inline && !isReviewingSubmission) {
      setIsReviewingSubmission(true)
      setFormError('')
      return
    }
    setIsSubmitting(true)
    setFormError('')
    try {
      await onSubmit({
        ...form,
        cargo_type: selectedCargo.cargo_name,
        containers: Number(form.containers),
        supportingFiles,
      })
    } catch (error) {
      setFormError(error.message)
    } finally {
      setIsSubmitting(false)
    }
  }

  async function submitManualCargoRequest() {
    if (customers && !form.customer_user_id) {
      setCargoError('Select a customer account before requesting cargo verification.')
      return
    }
    if (!manualCargoName.trim()) {
      setCargoError('Enter the custom cargo name to request verification.')
      return
    }
    if (editingManualRequestId && !manualCargoDetails.trim()) {
      setCargoError('Add the information requested by the administrator before resubmitting.')
      return
    }
    setActiveCargoRequest(true)
    setCargoError('')
    setCargoNotice('')
    try {
      const request = await apiRequest(
        editingManualRequestId
          ? `/api/cargo-verifications/${editingManualRequestId}/resubmit`
          : '/api/cargo-verifications',
        {
          method: editingManualRequestId ? 'PUT' : 'POST',
          body: JSON.stringify({
            cargo_name: manualCargoName,
            details: manualCargoDetails,
            ...(customers ? { customer_user_id: Number(form.customer_user_id) } : {}),
          }),
        },
      )
      const updatedRequest = request.verification_request
      setCargoRequests((current) => [
        updatedRequest,
        ...current.filter((item) => item.id !== updatedRequest.id),
      ])
      setManualCargoCatalog((current) => [
        {
          id: updatedRequest.manual_catalog_id,
          verification_id: updatedRequest.id,
          cargo_name: updatedRequest.cargo_name,
          workflow_status: updatedRequest.workflow_status,
          classification_status: updatedRequest.classification_status,
          restriction_type: updatedRequest.restriction_type,
          reason: updatedRequest.reason,
          admin_comment: updatedRequest.admin_comment,
        },
        ...current.filter((item) => item.id !== updatedRequest.manual_catalog_id),
      ])
      setEditingManualRequestId(null)
      setManualCargoName('')
      setManualCargoDetails('')
      setCargoNotice(
        editingManualRequestId
          ? 'Cargo details resubmitted for administrator review.'
          : 'Cargo verification request sent to the administrator.',
      )
    } catch (error) {
      setCargoError(error.message)
    } finally {
      setActiveCargoRequest(false)
    }
  }

  function editManualCargoRequest(request) {
    setEditingManualRequestId(request.id)
    setManualCargoName(request.cargo_name)
    setManualCargoDetails(request.details)
    setCargoError('')
    setCargoNotice('')
  }

  function selectApprovedManualCargo(request) {
    const sharedCargo = manualCargoCatalog.find(
      (cargo) => cargo.id === request.manual_catalog_id,
    )
    setCargoMode('manual')
    setForm((current) => ({
      ...current,
      cargo_type: sharedCargo?.cargo_name || request.cargo_name,
      cargo_source: 'manual',
      cargo_verification_id: sharedCargo?.verification_id
        ? String(sharedCargo.verification_id)
        : '',
    }))
    setFormError('')
  }

  return (
    <div
      className={inline ? 'customer-inline-quote' : 'modal-backdrop'}
      onMouseDown={inline ? undefined : (event) => { if (event.target === event.currentTarget) onClose() }}
    >
      <section
        className={`quote-modal${inline ? ' customer-inline-quote-panel' : ''}`}
        role={inline ? undefined : 'dialog'}
        aria-modal={inline ? undefined : true}
        aria-labelledby="quote-modal-title"
      >
        <div className="modal-heading">
          <div>
            <div className="form-kicker">{isReviewingSubmission && inline ? 'FINAL CHECK' : 'NEW REQUEST'}</div>
            <h2 id="quote-modal-title">{isReviewingSubmission && inline ? 'Review shipment details' : customers ? 'Create a quotation' : 'Request a quotation'}</h2>
            <p className="quote-modal-intro">
              {isReviewingSubmission && inline
                ? 'Check your shipment information and required documents before submitting.'
                : 'Add your cargo details and upload the documents needed for a reliable quotation.'}
            </p>
          </div>
          <button className="icon-button" type="button" aria-label="Close dialog" onClick={onClose}><Icon name="close" size={18} /></button>
        </div>
        <form className={isReviewingSubmission ? 'is-reviewing-submission' : ''} onSubmit={handleSubmit}>
          <div className="quotation-entry-fields">
          {customers && <>
            <label htmlFor="quote-customer">Quotation account</label>
            <select id="quote-customer" autoFocus value={form.customer_user_id} onChange={(event) => {
              setIsLoadingCargo(true)
              setCargoRequests([])
              setCargoError('')
              setForm((current) => ({
                ...current,
                customer_user_id: event.target.value,
                cargo_type: '',
                cargo_source: 'catalog',
                cargo_verification_id: '',
              }))
            }}>
              <option value="">Select an account</option>
              {customers.map((customer) => <option key={customer.id} value={customer.id}>
                {customer.full_name || customer.email} ({customer.email})
              </option>)}
            </select>
            {!customers.length && <p className="form-message">Create a customer account before creating a quotation.</p>}
          </>}
          <label htmlFor="quote-route">Shipping route</label>
          <select id="quote-route" value={form.route_id} onChange={(event) => {
            setForm((current) => ({ ...current, route_id: event.target.value }))
            setSupportingFiles({})
          }}>
            <option value="">Select a route</option>
            {routes.map((route) => <option key={route.route_id} value={route.route_id} disabled={route.pricing_status === 'not_found'}>
              {route.origin} → {route.destination} · {route.transit_days} days
              {` · ${getRouteRecommendationLabel(route)}`}
              {route.route_score != null ? ` · score ${route.route_score.toFixed(1)}` : ''}
              {route.pricing_status === 'success'
                ? ` · ${formatUsd(route.selling_price_per_container_usd)}/container`
                : ' · Pricing unavailable'}
            </option>)}
          </select>
          <fieldset className="cargo-workflow-options">
            <legend>Cargo verification</legend>
            <label className={`cargo-workflow-option${cargoMode === 'catalog' ? ' is-selected' : ''}`}>
              <input
                type="radio"
                name="cargo-workflow"
                checked={cargoMode === 'catalog'}
                onChange={() => {
                  setCargoMode('catalog')
                  setForm((current) => ({ ...current, cargo_type: '', cargo_source: 'catalog', cargo_verification_id: '' }))
                  setFormError('')
                }}
              />
              <span>
                <strong>Predefined cargo</strong>
                <small>Choose from the listed cargo types and review its status.</small>
              </span>
            </label>
            <label className={`cargo-workflow-option${cargoMode === 'manual' ? ' is-selected' : ''}`}>
              <input
                type="radio"
                name="cargo-workflow"
                checked={cargoMode === 'manual'}
                onChange={() => {
                  setCargoMode('manual')
                  setForm((current) => ({ ...current, cargo_type: '', cargo_source: 'manual', cargo_verification_id: '' }))
                  setFormError('')
                }}
              />
              <span>
                <strong>Manual cargo entry</strong>
                <small>Request administrator verification for cargo not listed.</small>
              </span>
            </label>
          </fieldset>
          {isLoadingCargo
            ? <p>Loading cargo types…</p>
            : cargoMode === 'catalog'
              ? <>
                <label htmlFor="quote-cargo">Cargo type</label>
                <select
                  id="quote-cargo"
                  value={form.cargo_type}
                  onChange={(event) => {
                    setForm((current) => ({
                      ...current,
                      cargo_type: event.target.value,
                      cargo_source: 'catalog',
                      cargo_verification_id: '',
                    }))
                    setFormError('')
                  }}
                >
                  <option value="">Select a cargo type</option>
                  {cargoCatalog.map((cargo) => (
                    <option key={cargo.cargo_name} value={cargo.cargo_name}>{cargo.cargo_name}</option>
                  ))}
                </select>
                {selectedCatalogCargo && <div className={`cargo-classification cargo-classification-${selectedCatalogCargo.status.toLowerCase()}`} role="status">
                  <strong>{selectedCatalogCargo.status}</strong>
                  <span>{selectedCatalogCargo.restriction_type}</span>
                  <p>{selectedCatalogCargo.reason}</p>
                  {selectedCatalogCargo.status === 'PENDING' && <small>Quotation submission is allowed, but administrator verification is required before approval.</small>}
                  {selectedCatalogCargo.status === 'RESTRICTED' && <small>This cargo cannot be submitted for quotation.</small>}
                </div>}
              </>
              : <section className="manual-cargo-panel" aria-labelledby="manual-cargo-title">
                <header className="manual-cargo-heading">
                  <div>
                    <span className="form-kicker">CARGO VERIFICATION</span>
                    <h3 id="manual-cargo-title">Manual cargo entry</h3>
                    <p>Submit cargo details for administrator review before requesting a quotation.</p>
                  </div>
                  <span className="manual-cargo-review-badge">Admin review</span>
                </header>
                <label htmlFor="manual-cargo-name">Custom cargo name</label>
                <input
                  id="manual-cargo-name"
                  maxLength={100}
                  placeholder="Enter the cargo name"
                  value={manualCargoName}
                  onChange={(event) => setManualCargoName(event.target.value)}
                />
                <label htmlFor="manual-cargo-details">Cargo details or requested information</label>
                <textarea
                  id="manual-cargo-details"
                  maxLength={2000}
                  placeholder="Describe the cargo and provide any requested details."
                  value={manualCargoDetails}
                  onChange={(event) => setManualCargoDetails(event.target.value)}
                  rows={3}
                />
                <button className="secondary-button manual-cargo-submit" type="button" disabled={activeCargoRequest} onClick={submitManualCargoRequest}>
                  {activeCargoRequest
                    ? 'Sending…'
                    : editingManualRequestId
                      ? 'Update and resubmit'
                      : 'Request cargo verification'}
                </button>
                <p className="cargo-workflow-note">Manual cargo stays UNKNOWN until an administrator reviews it. A matching name in the catalog will not be used to guess its status.</p>
                {manualCargoCatalog.length > 0 && <>
                  <div className="manual-cargo-catalog">
                    <div className="manual-cargo-subheading">
                      <strong>Shared manual cargo</strong>
                      <small>Select a cargo already submitted for review.</small>
                    </div>
                    <label htmlFor="shared-manual-cargo">Cargo from shared catalog</label>
                    <select
                      id="shared-manual-cargo"
                      value={form.cargo_type}
                      onChange={(event) => {
                        const selected = manualCargoCatalog.find(
                          (cargo) => cargo.cargo_name === event.target.value,
                        )
                        setForm((current) => ({
                          ...current,
                          cargo_type: selected?.cargo_name || '',
                          cargo_source: 'manual',
                          cargo_verification_id: selected?.verification_id
                            ? String(selected.verification_id)
                            : '',
                        }))
                        setFormError('')
                      }}
                    >
                      <option value="">Select shared manual cargo</option>
                      {manualCargoCatalog.map((cargo) => (
                        <option
                          key={cargo.id}
                          value={cargo.cargo_name}
                        >
                          {cargo.cargo_name} · {cargo.workflow_status.replaceAll('_', ' ')} · {cargo.classification_status}
                        </option>
                      ))}
                    </select>
                  </div>
                </>}
                <div className="manual-cargo-history">
                  {cargoRequests.length > 0
                    ? <>
                    <label className="cargo-request-search">
                      <span>Your cargo verification requests</span>
                      <input
                        type="search"
                        placeholder="Search cargo name or review status"
                        value={cargoRequestQuery}
                        onChange={(event) => setCargoRequestQuery(event.target.value)}
                      />
                    </label>
                    <div className="cargo-verification-list">
                      {filteredCargoRequests.map((request) => {
                        const needsCustomerAction = request.workflow_status === 'MORE_INFORMATION_REQUIRED'
                        const awaitingAdminReview = request.workflow_status === 'AWAITING_ADMIN_REVIEW'
                        return <article
                          className={`cargo-verification-item${needsCustomerAction || awaitingAdminReview ? ' cargo-verification-needs-attention' : ''}`}
                          key={request.id}
                        >
                          <div>
                            <strong>{request.cargo_name}</strong>
                            <span>{request.workflow_status.replaceAll('_', ' ')} · {request.classification_status}</span>
                          </div>
                          {needsCustomerAction
                            ? <small className="workflow-attention-label">Your action needed</small>
                            : awaitingAdminReview
                              ? <small className="workflow-attention-label">Awaiting admin review</small>
                              : null}
                          {request.reason && <p>{request.reason}</p>}
                          {request.admin_comment && <p className="customer-admin-message">Administrator: {request.admin_comment}</p>}
                          {request.workflow_status === 'MORE_INFORMATION_REQUIRED' && (
                            <button className="text-button" type="button" onClick={() => editManualCargoRequest(request)}>Update and resubmit details</button>
                          )}
                          {request.workflow_status === 'APPROVED' && request.classification_status === 'ALLOWED' && (
                            <button className="text-button" type="button" onClick={() => selectApprovedManualCargo(request)}>Use approved cargo for this quotation</button>
                          )}
                        </article>
                      })}
                      {!filteredCargoRequests.length && <p>No cargo requests match this search.</p>}
                    </div>
                  </>
                    : <div className="cargo-request-empty">
                      <strong>No verification requests yet</strong>
                      <p>Requests you submit here will appear in this section for status updates.</p>
                    </div>}
                </div>
                {selectedManualCargo && <div className={`cargo-classification cargo-classification-${selectedManualCargo.classification_status.toLowerCase()}`} role="status">
                  <strong>{selectedManualCargo.classification_status} · {selectedManualCargo.workflow_status.replaceAll('_', ' ')}</strong>
                  {selectedManualCargo.restriction_type && <span>{selectedManualCargo.restriction_type}</span>}
                  {selectedManualCargo.reason && <p>{selectedManualCargo.reason}</p>}
                  {selectedManualCargo.classification_status === 'RESTRICTED' && <small>This cargo cannot be submitted for quotation.</small>}
                </div>}
              </section>}
          {cargoError && <p className="form-message" role="alert">{cargoError}</p>}
          {cargoNotice && <p className="account-notice" role="status">{cargoNotice}</p>}
          <label htmlFor="quote-hs-code">HS code (optional)</label>
          <input
            id="quote-hs-code"
            inputMode="numeric"
            pattern="[0-9]{6,10}"
            maxLength={10}
            placeholder="6–10 digits, e.g. 850440"
            value={form.hs_code}
            onChange={(event) => setForm((current) => ({ ...current, hs_code: event.target.value }))}
          />
          <small className="hs-code-help">
            {form.hs_code.trim()
              ? 'Provided · pending admin verification'
              : 'Not provided. Confirm the correct code with a customs broker or official tariff source.'}
          </small>
          <label htmlFor="quote-containers">40 ft containers</label>
          <input id="quote-containers" type="number" min="1" max="500" value={form.containers} onChange={(event) => setForm((current) => ({ ...current, containers: event.target.value }))} />
          <section className="quotation-supporting-documents" aria-label="Supporting documents">
              <div className="quotation-supporting-heading">
                <strong>Supporting Documents</strong>
                <small>Commercial Invoice and Packing List are required. Other documents are optional.</small>
              </div>
              {SUPPORTING_DOCUMENT_TYPES.map((documentType) => (
                <label className="quotation-supporting-document" key={documentType}>
                  <span>
                    <strong>{documentType} · {REQUIRED_SUPPORTING_DOCUMENT_TYPES.includes(documentType) ? 'Required' : 'Optional'}</strong>
                    <small className={`quotation-document-status${supportingFiles[documentType] ? ' is-selected' : ''}`}>
                      {supportingFiles[documentType] ? 'Selected' : 'Pending upload'}
                    </small>
                  </span>
                  <input
                    type="file"
                    required={REQUIRED_SUPPORTING_DOCUMENT_TYPES.includes(documentType)}
                    accept=".pdf,.png,.jpg,.jpeg,application/pdf,image/png,image/jpeg"
                    onChange={(event) => {
                      const file = event.target.files?.[0]
                      setSupportingFiles((current) => {
                        const next = { ...current }
                        if (file) next[documentType] = file
                        else delete next[documentType]
                        return next
                      })
                    }}
                  />
                  <small>PDF / JPG / PNG · up to 10 MB</small>
                </label>
              ))}
          </section>
          </div>
          {inline && isReviewingSubmission && <section className="shipment-submit-review" aria-label="Review shipment before submission">
            <div className="shipment-submit-review-heading">
              <span className="form-kicker">FINAL CHECK</span>
              <h3>Review all shipment details</h3>
              <p>Confirm the route, price, weather, cargo, and files before submitting.</p>
            </div>
            <dl className="shipment-submit-review-grid">
              <div><dt>Route / ID</dt><dd>{selectedRoute?.origin} → {selectedRoute?.destination} · {selectedRoute?.route_id}</dd></div>
              <div><dt>Recommendation</dt><dd>{selectedRoute ? getRouteRecommendationLabel(selectedRoute) : 'Not selected'}</dd></div>
              <div><dt>Estimated price</dt><dd>{selectedRoute?.selling_price_per_container_usd != null
                ? `${formatUsd(selectedRoute.selling_price_per_container_usd)} / container · ${formatUsd(selectedRoute.selling_price_per_container_usd * Number(form.containers))} total`
                : 'Unavailable'}</dd></div>
              <div><dt>Weather</dt><dd>{selectedRoute
                ? `${getRouteWeatherRisk(selectedRoute).label} · ${selectedRoute.weather?.weather_condition || 'Condition unavailable'}`
                : 'Unavailable'}</dd></div>
              <div><dt>Cargo type</dt><dd>{selectedCargo?.cargo_name || 'Not selected'}</dd></div>
              <div><dt>HS code provided</dt><dd>{form.hs_code.trim() ? 'Yes' : 'No'}</dd></div>
              <div><dt>Restricted cargo</dt><dd>{selectedCargo?.status === 'RESTRICTED' || selectedCargo?.classification_status === 'RESTRICTED' ? 'Yes' : 'No'}</dd></div>
              <div><dt>Restriction type</dt><dd>{selectedCargo?.restriction_type || 'None'}</dd></div>
              <div><dt>Containers</dt><dd>{form.containers} × 40 ft</dd></div>
              <div><dt>Customs status</dt><dd>Pending document and administrator verification</dd></div>
            </dl>
            {selectedRoute && <>
              <PricingBreakdown
                quote={{
                  ...selectedRoute,
                  total_quotation_usd: selectedRoute.selling_price_per_container_usd
                    * Number(form.containers),
                }}
                customerView
              />
              <WeatherBreakdown quote={selectedRoute} open />
            </>}
            <details className="pricing-breakdown shipment-submit-review-documents">
              <summary>Supporting document check</summary>
              <ul>
                {SUPPORTING_DOCUMENT_TYPES.map((documentType) => (
                  <li key={documentType}>
                    <span>{documentType}{REQUIRED_SUPPORTING_DOCUMENT_TYPES.includes(documentType) ? ' · Required' : ' · Optional'}</span>
                    <strong className={supportingFiles[documentType] ? 'document-ready' : 'document-not-selected'}>
                      {supportingFiles[documentType]
                        ? `Yes · ${supportingFiles[documentType].name}`
                        : 'No'}
                    </strong>
                    {supportingFiles[documentType] && (
                      <button
                        type="button"
                        className="view-all"
                        onClick={() => openSupportingFile(supportingFiles[documentType])}
                      >
                        View
                      </button>
                    )}
                  </li>
                ))}
              </ul>
              <small>Selected files upload after you confirm. Admin document verification will be shown in the saved customs report.</small>
            </details>
          </section>}
          {formError && <p className="form-message" role="alert">{formError}</p>}
          <div className="modal-actions">
            <button className="cancel-button" type="button" onClick={isReviewingSubmission && inline ? () => setIsReviewingSubmission(false) : onClose}>
              {isReviewingSubmission && inline ? 'Back to edit' : 'Cancel'}
            </button>
            <button className="primary-button" type="submit" disabled={isSubmitting || isLoadingCargo || !canSubmitCargo || !routes.length || (customers && !customers.length) || selectedRoute?.pricing_status === 'not_found'}>
              {isSubmitting
                ? 'Submitting…'
                : inline
                  ? isReviewingSubmission ? 'Confirm & submit' : 'Review shipment'
                  : 'Submit request'}
              <Icon name="arrow" size={16} />
            </button>
          </div>
        </form>
      </section>
    </div>
  )
}

function AccountDialog({ onClose, onSubmit }) {
  const [account, setAccount] = useState({
    full_name: '', pronouns: '', organization: '', email: '', password: '',
    phone: '', country: '', state: '', address: '', pincode: '',
  })
  const [captcha, setCaptcha] = useState(null)
  const [captchaAnswer, setCaptchaAnswer] = useState('')
  const [captchaError, setCaptchaError] = useState('')
  const [isLoadingCaptcha, setIsLoadingCaptcha] = useState(true)
  const [formError, setFormError] = useState('')
  const [isSubmitting, setIsSubmitting] = useState(false)

  async function refreshCaptcha() {
    setCaptcha(null)
    setCaptchaAnswer('')
    setCaptchaError('')
    setIsLoadingCaptcha(true)
    try {
      setCaptcha(await requestCaptchaChallenge())
    } catch (error) {
      setCaptchaError(error.message)
    } finally {
      setIsLoadingCaptcha(false)
    }
  }

  useEffect(() => {
    let active = true
    requestCaptchaChallenge()
      .then((challenge) => { if (active) setCaptcha(challenge) })
      .catch((error) => { if (active) setCaptchaError(error.message) })
      .finally(() => { if (active) setIsLoadingCaptcha(false) })
    return () => { active = false }
  }, [])

  async function handleSubmit(event) {
    event.preventDefault()
    if (account.password.length < 12) {
      setFormError('Choose a password with at least 12 characters.')
      return
    }
    if (!captcha || !captchaAnswer.trim()) {
      setFormError('Complete the CAPTCHA challenge to continue.')
      return
    }
    setIsSubmitting(true)
    setFormError('')
    try {
      await onSubmit({
        ...account,
        captcha_challenge_id: captcha.challenge_id,
        captcha_answer: captchaAnswer.trim(),
      })
    } catch (error) {
      setFormError(error.message)
      refreshCaptcha()
    } finally {
      setIsSubmitting(false)
    }
  }

  return (
    <div className="modal-backdrop" onMouseDown={(event) => { if (event.target === event.currentTarget) onClose() }}>
      <section className="quote-modal" role="dialog" aria-modal="true" aria-labelledby="account-modal-title">
        <div className="modal-heading">
          <div><div className="form-kicker">CUSTOMER ACCESS</div><h2 id="account-modal-title">Create an account</h2></div>
          <button className="icon-button" type="button" aria-label="Close dialog" onClick={onClose}><Icon name="close" size={18} /></button>
        </div>
        <form onSubmit={handleSubmit}>
          <label htmlFor="account-name">Full name</label>
          <input id="account-name" autoFocus placeholder="Customer name" value={account.full_name} onChange={(event) => setAccount((current) => ({ ...current, full_name: event.target.value }))} required />
          <label htmlFor="account-pronouns">Pronouns (optional)</label>
          <select id="account-pronouns" value={account.pronouns} onChange={(event) => setAccount((current) => ({ ...current, pronouns: event.target.value }))}>
            <option value="">Select pronouns</option>
            <option value="He/Him">He/Him</option>
            <option value="She/Her">She/Her</option>
            <option value="They/Them">They/Them</option>
            <option value="Prefer not to say">Prefer not to say</option>
          </select>
          <div className="account-dialog-grid">
            <div><label htmlFor="account-organization">Organization</label><input id="account-organization" placeholder="Company name" value={account.organization} onChange={(event) => setAccount((current) => ({ ...current, organization: event.target.value }))} /></div>
            <div><label htmlFor="account-phone">Phone</label><input id="account-phone" type="tel" placeholder="Phone number" value={account.phone} onChange={(event) => setAccount((current) => ({ ...current, phone: event.target.value }))} /></div>
            <div><label htmlFor="account-country">Country</label><input id="account-country" placeholder="Country" value={account.country} onChange={(event) => setAccount((current) => ({ ...current, country: event.target.value }))} /></div>
            <div><label htmlFor="account-state">State / province</label><input id="account-state" placeholder="State or province" value={account.state} onChange={(event) => setAccount((current) => ({ ...current, state: event.target.value }))} /></div>
            <div><label htmlFor="account-pincode">Postal / ZIP code</label><input id="account-pincode" placeholder="Postal code" value={account.pincode} onChange={(event) => setAccount((current) => ({ ...current, pincode: event.target.value }))} /></div>
          </div>
          <label htmlFor="account-address">Address</label>
          <input id="account-address" placeholder="Street address" value={account.address} onChange={(event) => setAccount((current) => ({ ...current, address: event.target.value }))} />
          <label htmlFor="account-email">Email</label>
          <input id="account-email" type="email" placeholder="customer@company.com" value={account.email} onChange={(event) => setAccount((current) => ({ ...current, email: event.target.value }))} required />
          <label htmlFor="account-password">Temporary password (12+ characters)</label>
          <input id="account-password" type="password" autoComplete="new-password" value={account.password} onChange={(event) => setAccount((current) => ({ ...current, password: event.target.value }))} required minLength="12" />
          <CaptchaField
            idPrefix="account"
            challenge={captcha}
            answer={captchaAnswer}
            error={captchaError}
            isLoading={isLoadingCaptcha}
            onAnswerChange={setCaptchaAnswer}
            onRefresh={refreshCaptcha}
          />
          {formError && <p className="form-message" role="alert">{formError}</p>}
          <div className="modal-actions"><button className="cancel-button" type="button" onClick={onClose}>Cancel</button><button className="primary-button" type="submit" disabled={isSubmitting || !captcha}>{isSubmitting ? 'Creating…' : 'Create customer account'} <Icon name="arrow" size={16} /></button></div>
        </form>
      </section>
    </div>
  )
}

function ProfileEditor({ user, onClose, onSave }) {
  const [profile, setProfile] = useState({
    full_name: user.full_name || '',
    pronouns: user.pronouns || '',
    organization: user.organization || '',
    designation: user.designation || '',
    phone: user.phone || '',
    country: user.country || '',
    state: user.state || '',
    address: user.address || '',
    pincode: user.pincode || '',
  })
  const [formError, setFormError] = useState('')
  const [isSaving, setIsSaving] = useState(false)

  async function handleSubmit(event) {
    event.preventDefault()
    if (profile.full_name.trim().length < 2) {
      setFormError('Enter your full name.')
      return
    }
    setIsSaving(true)
    setFormError('')
    try {
      await onSave(profile)
      onClose()
    } catch (error) {
      setFormError(error.message)
    } finally {
      setIsSaving(false)
    }
  }

  const fields = [
    ['full_name', 'Full name', 'Your full name'],
    ['organization', 'Organization', 'Company or organization'],
    ['designation', 'Designation', 'Job title'],
    ['phone', 'Phone', 'Phone number'],
    ['country', 'Country', 'Country'],
    ['state', 'State / province', 'State or province'],
    ['pincode', 'Postal / ZIP code', 'Postal code'],
  ]

  return (
    <div className="modal-backdrop" onMouseDown={(event) => { if (event.target === event.currentTarget) onClose() }}>
      <section className="quote-modal profile-editor-modal" role="dialog" aria-modal="true" aria-labelledby="profile-editor-title">
        <div className="modal-heading">
          <div><div className="form-kicker">ACCOUNT SETTINGS</div><h2 id="profile-editor-title">Edit profile</h2></div>
          <button className="icon-button" type="button" aria-label="Close dialog" onClick={onClose}><Icon name="close" size={18} /></button>
        </div>
        <form onSubmit={handleSubmit}>
          <label htmlFor="profile-pronouns">Pronouns</label>
          <select id="profile-pronouns" value={profile.pronouns} onChange={(event) => setProfile((current) => ({ ...current, pronouns: event.target.value }))}>
            <option value="">Prefer not to say</option>
            <option value="He/Him">He/Him</option>
            <option value="She/Her">She/Her</option>
            <option value="They/Them">They/Them</option>
            <option value="Prefer not to say">Prefer not to say</option>
          </select>
          <div className="profile-editor-grid">
            {fields.map(([name, label, placeholder]) => (
              <div key={name}>
                <label htmlFor={`profile-${name}`}>{label}</label>
                <input
                  id={`profile-${name}`}
                  type={name === 'phone' ? 'tel' : 'text'}
                  autoComplete={name === 'full_name' ? 'name' : name === 'phone' ? 'tel' : undefined}
                  value={profile[name]}
                  placeholder={placeholder}
                  onChange={(event) => {
                    const value = event.target.value
                    setProfile((current) => ({ ...current, [name]: value }))
                  }}
                />
              </div>
            ))}
          </div>
          <label htmlFor="profile-address">Address</label>
          <textarea
            id="profile-address"
            autoComplete="street-address"
            value={profile.address}
            placeholder="Street address"
            onChange={(event) => setProfile((current) => ({ ...current, address: event.target.value }))}
          />
          {formError && <p className="form-message" role="alert">{formError}</p>}
          <div className="modal-actions"><button className="cancel-button" type="button" onClick={onClose}>Cancel</button><button className="primary-button" type="submit" disabled={isSaving}>{isSaving ? 'Saving…' : 'Save profile'} <Icon name="check" size={16} /></button></div>
        </form>
      </section>
    </div>
  )
}

function CustomerRevisionForm({ quote, routes, isSubmitting, onSubmit, onCancel }) {
  const [routeId, setRouteId] = useState(quote.routeId)
  const [cargoType, setCargoType] = useState(quote.cargo)
  const [containers, setContainers] = useState(quote.containers)
  const [alternativeIndex, setAlternativeIndex] = useState(null)
  const originalTotal = quote.originalData?.pricing?.quotation?.total_quotation_usd
  const revisedTotal = quote.updatedData?.pricing?.quotation?.total_quotation_usd

  function chooseAlternative(option, index) {
    setAlternativeIndex(index)
    if (option.route_id) setRouteId(option.route_id)
  }

  function submitRevision(event) {
    event.preventDefault()
    onSubmit({
      action: alternativeIndex == null ? 'ACCEPT' : 'SELECT_ALTERNATIVE',
      alternative_index: alternativeIndex,
      route_id: routeId,
      cargo_type: cargoType.trim(),
      containers: Number(containers),
    })
  }

  return (
    <form className="revision-review-panel" onSubmit={submitRevision}>
      <div className="revision-review-heading">
        <div><strong>Review & update your quotation</strong><small>Check the revised terms, make any changes, then submit for final approval.</small></div>
        {quote.expiresAt && <small>Expires {new Date(quote.expiresAt).toLocaleString()}</small>}
      </div>
      {quote.changeReason && <span className="revision-reason">{quote.changeReason.replaceAll('_', ' ')}</span>}
      {quote.adminComment && <p className="revision-admin-note">{quote.adminComment}</p>}

      {(Number.isFinite(originalTotal) || Number.isFinite(revisedTotal)) && (
        <div className="revision-price-comparison">
          <div><small>Original quotation</small><strong>{formatUsd(originalTotal ?? quote.totalQuotation)}</strong></div>
          <span aria-hidden="true">→</span>
          <div><small>Updated quotation</small><strong>{formatUsd(revisedTotal ?? quote.totalQuotation)}</strong></div>
        </div>
      )}

      <div className="revision-edit-fields">
        <label>
          Route
          <select value={routeId} onChange={(event) => { setRouteId(event.target.value); setAlternativeIndex(null) }}>
            {routes.map((route) => <option key={route.route_id} value={route.route_id}>{route.origin} → {route.destination}</option>)}
          </select>
        </label>
        <label>
          Cargo type
          <input value={cargoType} maxLength={100} onChange={(event) => setCargoType(event.target.value)} required />
        </label>
        <label>
          Containers
          <input type="number" min="1" max="500" value={containers} onChange={(event) => setContainers(event.target.value)} required />
        </label>
      </div>

      {quote.alternativeOptions.length > 0 && (
        <fieldset className="revision-alternative-list">
          <legend>Admin suggested alternatives <span>(optional)</span></legend>
          {quote.alternativeOptions.map((option, index) => (
            <label className={alternativeIndex === index ? 'selected' : ''} key={`${option.label}-${index}`}>
              <input
                type="radio"
                name={`alternative-${quote.rawId}`}
                checked={alternativeIndex === index}
                onChange={() => chooseAlternative(option, index)}
              />
              <span><strong>{option.label}</strong>{option.route_id && <small>Route: {option.route_id}</small>}{option.date && <small>Date: {option.date}</small>}</span>
            </label>
          ))}
        </fieldset>
      )}

      <div className="revision-submit-row">
        <span>Submitting sends your updated terms to AMFO for final approval.</span>
        <div>
          <button type="button" className="cancel-button" disabled={isSubmitting} onClick={onCancel}>Cancel quotation</button>
          <button type="submit" className="primary-button" disabled={isSubmitting || !cargoType.trim()}>
            {isSubmitting ? 'Submitting…' : 'Submit revised quotation'}
          </button>
        </div>
      </div>
    </form>
  )
}

function QuotationDetailModal({ quote, onClose, onUpdateStatus, onUpdateCustomsStatus }) {
  const [isUpdating, setIsUpdating] = useState(false)
  const [error, setError] = useState('')
  const [statusNotice, setStatusNotice] = useState('')
  const [currentStatus, setCurrentStatus] = useState(quote.status)
  const [adminComment, setAdminComment] = useState(quote.adminComment || '')
  const [customsStatus, setCustomsStatus] = useState(quote.customsStatusCode || 'PENDING_VERIFICATION')
  const [customsStatusComment, setCustomsStatusComment] = useState(quote.customsStatusComment || '')
  const [customsStatusError, setCustomsStatusError] = useState('')
  const [isSavingCustomsStatus, setIsSavingCustomsStatus] = useState(false)
  const [changeReason, setChangeReason] = useState('OTHER')
  const [alternativeText, setAlternativeText] = useState('')
  const [expiresHours, setExpiresHours] = useState(24)
  const [customsDocuments, setCustomsDocuments] = useState([])
  const [customsDocumentsError, setCustomsDocumentsError] = useState('')
  const [isLoadingCustomsDocuments, setIsLoadingCustomsDocuments] = useState(true)
  const [customsAssessment, setCustomsAssessment] = useState(null)
  const [customsAssessmentError, setCustomsAssessmentError] = useState('')
  const [isLoadingCustomsAssessment, setIsLoadingCustomsAssessment] = useState(true)
  const [quotationFeedback, setQuotationFeedback] = useState(null)
  const [quotationFeedbackError, setQuotationFeedbackError] = useState('')
  const [isLoadingQuotationFeedback, setIsLoadingQuotationFeedback] = useState(true)
  const [previewDocument, setPreviewDocument] = useState(null)

  useEffect(() => {
    let active = true
    Promise.allSettled([
      apiRequest(`/api/admin/customs-documents?quotation_id=${quote.rawId}`),
      apiRequest(`/api/admin/quotations/${quote.rawId}/feedback`),
      apiRequest(`/api/admin/quotations/${quote.rawId}/customs-assessment`),
    ]).then(([documentsResult, feedbackResult, assessmentResult]) => {
      if (!active) return
      if (documentsResult.status === 'fulfilled') {
        setCustomsDocuments(documentsResult.value.documents)
      } else {
        setCustomsDocumentsError(documentsResult.reason.message)
      }
      if (feedbackResult.status === 'fulfilled') {
        setQuotationFeedback(feedbackResult.value.feedback)
      } else {
        setQuotationFeedbackError(feedbackResult.reason.message)
      }
      if (assessmentResult.status === 'fulfilled') {
        setCustomsAssessment(assessmentResult.value.assessment)
      } else {
        setCustomsAssessmentError(assessmentResult.reason.message)
      }
      setIsLoadingCustomsDocuments(false)
      setIsLoadingCustomsAssessment(false)
      setIsLoadingQuotationFeedback(false)
    }).catch((requestError) => {
      if (active) {
        setCustomsDocumentsError(requestError.message)
        setCustomsAssessmentError(requestError.message)
        setQuotationFeedbackError(requestError.message)
        setIsLoadingCustomsDocuments(false)
        setIsLoadingCustomsAssessment(false)
        setIsLoadingQuotationFeedback(false)
      }
    })
    return () => { active = false }
  }, [quote.rawId])

  const latestCustomsDocumentByType = new Map()
  for (const documentRecord of customsDocuments) {
    if (!latestCustomsDocumentByType.has(documentRecord.document_type)) {
      latestCustomsDocumentByType.set(documentRecord.document_type, documentRecord)
    }
  }
  const missingRequiredCustomsDocuments = REQUIRED_SUPPORTING_DOCUMENT_TYPES.filter(
    (documentType) => latestCustomsDocumentByType.get(documentType)?.status !== 'APPROVED',
  )

  async function handleStatusChange(newStatus) {
    setIsUpdating(true)
    setError('')
    setStatusNotice('')
    try {
      const updated = await onUpdateStatus(quote.rawId, newStatus, adminComment)
      setCurrentStatus(updated.status)
      if (updated.canonicalStatus === 'APPROVED') {
        setStatusNotice('Quotation approved successfully.')
      }
    } catch (err) {
      setError(err.message || 'Failed to update status.')
    } finally {
      setIsUpdating(false)
    }
  }

  async function handleCustomsStatusUpdate(event) {
    event.preventDefault()
    setIsSavingCustomsStatus(true)
    setCustomsStatusError('')
    try {
      const updated = await onUpdateCustomsStatus(
        quote.rawId,
        customsStatus,
        customsStatusComment,
      )
      setCustomsStatus(updated.customsStatusCode)
      setCustomsStatusComment(updated.customsStatusComment)
      if (updated.customsAssessment) {
        setCustomsAssessment(updated.customsAssessment)
      }
    } catch (updateError) {
      setCustomsStatusError(updateError.message)
    } finally {
      setIsSavingCustomsStatus(false)
    }
  }

  async function handleRevisionRequest() {
    setIsUpdating(true)
    setError('')
    try {
      const alternatives = alternativeText
        .split('\n')
        .map((line) => line.trim())
        .filter(Boolean)
        .map((label) => ({ label }))
      const result = await apiRequest(`/api/admin/quotations/${quote.rawId}/revision`, {
        method: 'POST',
        body: JSON.stringify({
          change_reason: changeReason,
          admin_note: adminComment,
          alternative_options: alternatives,
          expires_hours: expiresHours,
        }),
      })
      setCurrentStatus(result.quotation.status_label)
    } catch (err) {
      setError(err.message || 'Failed to send the revision.')
    } finally {
      setIsUpdating(false)
    }
  }

  return (
    <>
    <div className="modal-backdrop" onMouseDown={(e) => { if (e.target === e.currentTarget) onClose() }}>
      <section className="quote-modal quote-verify-modal" role="dialog" aria-modal="true" aria-labelledby="verify-modal-title">
        <div className="modal-heading">
          <div>
            <div className="form-kicker">VERIFICATION & DETAILS</div>
            <h2 id="verify-modal-title">Quotation {quote.id}</h2>
          </div>
          <button className="icon-button" type="button" aria-label="Close dialog" onClick={onClose}><Icon name="close" size={18} /></button>
        </div>

        <div className="verify-details-grid">
          <div className="verify-block">
            <span className="verify-label">Submission Date & Time</span>
            <div className="verify-val-row">
              <Icon name="clock" size={14} />
              <strong>{quote.date}</strong>
            </div>
            <small className="verify-sub">{quote.dayOfWeek}, {quote.date}</small>
          </div>

          <div className="verify-block">
            <span className="verify-label">Customer</span>
            <strong>{quote.company}</strong>
            {quote.customerEmail && <small className="verify-sub">{quote.customerEmail}</small>}
          </div>

          <div className="verify-block">
            <span className="verify-label">Shipping Route</span>
            <strong>{quote.route}</strong>
            <small className="verify-sub">{quote.originPort} → {quote.destinationPort}</small>
          </div>

          <div className="verify-block">
            <span className="verify-label">Cargo & Containers</span>
            <strong>{quote.cargo}</strong>
            <small className="verify-sub">{quote.containers} × 40ft Container{quote.containers > 1 ? 's' : ''}</small>
            <small className="verify-sub">
              {quote.cargoClassificationStatus} · {quote.cargoRestrictionType || 'Unclassified'}
            </small>
            {quote.cargoClassificationStatus === 'PENDING' && <small className="verify-sub">
              Administrator verification required: {quote.cargoReason}
            </small>}
          </div>

          <div className="verify-block">
            <span className="verify-label">HS Code</span>
            <strong>{quote.hsCode || 'Not provided'}</strong>
            <small className="verify-sub">{quote.hsCode ? 'Customer-provided; tariff classification requires review' : 'Customer did not provide a code'}</small>
          </div>

          <div className="verify-block">
            <span className="verify-label">Customs Status</span>
            <strong>{CUSTOMS_STATUS_LABELS[customsStatus] || 'Pending Verification'}</strong>
            {customsStatusComment && <small className="verify-sub">{customsStatusComment}</small>}
          </div>

          <div className="verify-block">
            <span className="verify-label">Estimated Quotation</span>
            <strong className="verify-price">{quote.amount}</strong>
            {quote.sellingRate != null && <small className="verify-sub">${quote.sellingRate.toFixed(2)} selling / container</small>}
            {quote.baseRate != null && <small className="verify-sub">Base freight: ${quote.baseRate.toLocaleString()} / container</small>}
            {quote.pricingError && <small className="verify-sub">{quote.pricingError}</small>}
          </div>

          <div className="verify-block">
            <span className="verify-label">Current Verification Status</span>
            <span className={`status-pill status-${currentStatus.toLowerCase().replace(/\s+/g, '-')}`}>
              <i />{currentStatus}
            </span>
          </div>
        </div>

        <PricingBreakdown quote={quote} />
        <WeatherBreakdown quote={quote} />
        <details className="pricing-breakdown quotation-feedback-admin">
          <summary>
            Customer feedback
            {quotationFeedback && ` · ${quotationFeedback.rating} / 5`}
          </summary>
          {isLoadingQuotationFeedback
            ? <p>Loading customer feedback…</p>
            : quotationFeedbackError
              ? <p className="quote-error" role="alert">{quotationFeedbackError}</p>
              : quotationFeedback
                ? <article>
                  <strong>{quotationFeedback.full_name || quotationFeedback.email}</strong>
                  <small>{quotationFeedback.email} · {quotationFeedback.created_at}</small>
                  <p>{quotationFeedback.comment}</p>
                </article>
                : <p>The customer has not submitted feedback for this quotation.</p>}
        </details>
        <details className="pricing-breakdown customs-document-breakdown">
          <summary>Supporting documents ({customsDocuments.length})</summary>
          {isLoadingCustomsDocuments
            ? <p>Loading documents…</p>
            : customsDocumentsError
              ? <p className="quote-error" role="alert">{customsDocumentsError}</p>
              : customsDocuments.length
                ? <div className="customs-verify-document-list">
                  {customsDocuments.map((documentRecord) => (
                    <article key={documentRecord.id}>
                      <div>
                        <strong>{documentRecord.document_type}</strong>
                        <span className={`customs-upload-status customs-upload-status-${documentRecord.status.toLowerCase()}`}>
                          {formatDocumentStatus(documentRecord.status)}
                        </span>
                      </div>
                      <small>{documentRecord.original_filename} · {new Date(`${documentRecord.uploaded_at.replace(' ', 'T')}Z`).toLocaleString()}</small>
                      {documentRecord.admin_comment && <small>Admin note: {documentRecord.admin_comment}</small>}
                      <button
                        type="button"
                        className="view-all"
                        onClick={() => setPreviewDocument(documentRecord)}
                      >
                        View document
                      </button>
                    </article>
                  ))}
                </div>
                : <p>No supporting documents have been uploaded for this quotation.</p>}
        </details>

        <form className="verify-action-section customs-status-review" onSubmit={handleCustomsStatusUpdate}>
          <span className="verify-action-title">Customs Review</span>
          <p>Review the HS code and documents before setting a customs status. This is separate from quotation approval and does not represent final customs clearance.</p>
          {isLoadingCustomsAssessment
            ? <p className="form-message" role="status">Checking quotation documents…</p>
            : customsAssessmentError
              ? <p className="form-message" role="alert">{customsAssessmentError}</p>
              : customsAssessment && <>
                <p className="form-message" role="status">
                  Document assessment: {CUSTOMS_STATUS_LABELS[customsAssessment.customs_status] || customsAssessment.customs_status}.
                  {' '}{customsAssessment.recommendation}
                </p>
              <div className="customs-verify-document-list" aria-label="Customs document assessment">
                {customsAssessment.documents.map((documentRecord) => (
                  <article key={documentRecord.document_type}>
                    <div>
                      <strong>{documentRecord.document_type}{documentRecord.required ? ' · Required' : ' · Optional'}</strong>
                      <span className={`customs-upload-status customs-upload-status-${documentRecord.status.toLowerCase()}`}>
                        {formatDocumentStatus(documentRecord.status)}
                      </span>
                    </div>
                    {documentRecord.admin_comment && <small>Admin note: {documentRecord.admin_comment}</small>}
                  </article>
                ))}
              </div>
                <p className="form-message">
                  {customsAssessment.hs_code_provided ? 'An HS code was provided.' : 'No HS code was provided.'}
                  {' '}HS-code requirements and cargo restrictions are not automatically evaluated because no rules source is configured.
                </p>
              </>}
          {customsDocuments.some((documentRecord) => documentRecord.status === 'PENDING') && (
            <p className="form-message" role="status">Review all uploaded documents before setting this status.</p>
          )}
          {!isLoadingCustomsDocuments && missingRequiredCustomsDocuments.length > 0 && (
            <p className="form-message" role="status">The Commercial Invoice and Packing List must both be uploaded and approved before setting this status.</p>
          )}
          <label htmlFor="customs-review-status">Customs status</label>
          <select
            id="customs-review-status"
            value={customsStatus}
            onChange={(event) => setCustomsStatus(event.target.value)}
          >
            <option value="PENDING_VERIFICATION">Pending Verification</option>
            <option value="VALID">Valid</option>
            <option value="WARNING">Warning</option>
            <option value="RESTRICTED">Restricted</option>
          </select>
          <label htmlFor="customs-status-comment">Admin note</label>
          <textarea
            id="customs-status-comment"
            maxLength={1000}
            value={customsStatusComment}
            placeholder="Required for Warning or Restricted."
            onChange={(event) => setCustomsStatusComment(event.target.value)}
          />
          {customsStatusError && <p className="form-message" role="alert">{customsStatusError}</p>}
          <button
            type="submit"
            className="primary-button"
            disabled={
              isSavingCustomsStatus ||
              customsStatus === 'PENDING_VERIFICATION' ||
              customsDocuments.some((documentRecord) => documentRecord.status === 'PENDING') ||
              missingRequiredCustomsDocuments.length > 0
            }
          >
            {isSavingCustomsStatus ? 'Saving…' : 'Save customs status'}
          </button>
        </form>

        {quote.priceChanged && (
          <p className="form-message" role="alert">
            Pricing changed after submission. Review the latest price before approval.
          </p>
        )}
        {quote.marginChanged && (
          <p className="customer-change-message" role="alert">
            Margin changed after submission. Review the latest target margin and selling price.
          </p>
        )}
        {quote.livePricingSummary && quote.originalPricingSummary && (
          <div className="customer-change-comparison">
            <span><strong>Old quotation:</strong> {formatUsd(quote.originalPricingSummary.total_quotation_usd)}</span>
            <span><strong>Latest quotation:</strong> {formatUsd(quote.livePricingSummary.total_quotation_usd)}</span>
            <span><strong>Old margin:</strong> {quote.originalPricingSummary.target_margin_percent.toFixed(2)}%</span>
            <span><strong>Latest margin:</strong> {quote.livePricingSummary.target_margin_percent.toFixed(2)}%</span>
          </div>
        )}
        <div className="verify-action-section">
          <label htmlFor="admin-quote-comment">Admin comment</label>
          <textarea
            id="admin-quote-comment"
            value={adminComment}
            maxLength={1000}
            placeholder="Add a review note, route change request, or approval note..."
            onChange={(event) => setAdminComment(event.target.value)}
          />
          <div className="revision-admin-fields">
            <label>
              Change reason
              <select value={changeReason} onChange={(event) => setChangeReason(event.target.value)}>
                <option value="PRICE_UPDATE">Price update</option>
                <option value="WEATHER_ALERT">Weather alert</option>
                <option value="ROUTE_CHANGE">Route change</option>
                <option value="OTHER">Other</option>
              </select>
            </label>
            <label>
              Valid for (hours)
              <input type="number" min="1" max="168" value={expiresHours} onChange={(event) => setExpiresHours(Number(event.target.value))} />
            </label>
            <label>
              Alternative routes or dates customers can select (one per line)
              <textarea value={alternativeText} onChange={(event) => setAlternativeText(event.target.value)} placeholder="Via Singapore — 14 May&#10;Via Colombo — 16 May" />
              <small>Use Admin comment for the full explanation. Each line here becomes a separate selectable option for the customer.</small>
            </label>
          </div>
          <button
            type="button"
            className="secondary-button"
            disabled={isUpdating || !adminComment.trim()}
            onClick={handleRevisionRequest}
          >
            Request revision / Send alert
          </button>
        </div>

        <div className="verify-action-section">
          <span className="verify-action-title">Verify & Update Status:</span>
          {error && <p className="form-message" role="alert">{error}</p>}
          {statusNotice && <p className="quotation-approval-success" role="status"><Icon name="check" size={15} />{statusNotice}</p>}
          <div className="verify-status-buttons">
            <button
              type="button"
              className={`verify-btn btn-approve ${currentStatus === 'Approved' ? 'active' : ''}`}
              disabled={isUpdating || currentStatus === 'Approved'}
              onClick={() => handleStatusChange('APPROVED')}
            >
              <Icon name="check" size={14} /> Approve
            </button>
            <button
              type="button"
              className={`verify-btn btn-review ${currentStatus === 'Changes Requested' ? 'active' : ''}`}
              disabled={isUpdating || currentStatus === 'Changes Requested'}
              onClick={() => handleStatusChange('CHANGES_REQUESTED')}
            >
              <Icon name="clock" size={14} /> Changes Requested
            </button>
            <button
              type="button"
              className={`verify-btn btn-pending ${currentStatus === 'Pending' ? 'active' : ''}`}
              disabled={isUpdating || currentStatus === 'Submitted'}
              onClick={() => handleStatusChange('PENDING_APPROVAL')}
            >
              Pending
            </button>
            <button
              type="button"
              className={`verify-btn btn-reject ${currentStatus === 'Rejected' ? 'active' : ''}`}
              disabled={isUpdating || currentStatus === 'Rejected'}
              onClick={() => handleStatusChange('CANCELLED')}
            >
              <Icon name="close" size={14} /> Reject
            </button>
          </div>
        </div>

        <div className="modal-actions">
          <button className="primary-button" type="button" onClick={onClose}>Done</button>
        </div>
      </section>
    </div>
    {previewDocument && <CustomsDocumentPreview documentRecord={previewDocument} onClose={() => setPreviewDocument(null)} />}
    </>
  )
}

function ShipmentStatusDialog({ quote, onClose, onUpdateStatus }) {
  const [shipmentStatus, setShipmentStatus] = useState(quote.shipmentStatus)
  const [error, setError] = useState('')
  const [isUpdating, setIsUpdating] = useState(false)

  async function handleSubmit(event) {
    event.preventDefault()
    setIsUpdating(true)
    setError('')
    try {
      await onUpdateStatus(quote.rawId, shipmentStatus)
    } catch (updateError) {
      setError(updateError.message)
      setIsUpdating(false)
    }
  }

  return (
    <div className="modal-backdrop" onMouseDown={(event) => { if (event.target === event.currentTarget) onClose() }}>
      <section className="quote-modal" role="dialog" aria-modal="true" aria-labelledby="shipment-status-title">
        <div className="modal-heading">
          <div>
            <div className="form-kicker">SHIPMENT PROGRESS</div>
            <h2 id="shipment-status-title">Update {quote.id}</h2>
          </div>
          <button className="icon-button" type="button" aria-label="Close dialog" onClick={onClose}><Icon name="close" size={18} /></button>
        </div>
        <p className="shipment-status-route">{quote.company} · {quote.route}</p>
        <form onSubmit={handleSubmit}>
          <label htmlFor="shipment-status">Current shipment milestone</label>
          <select
            id="shipment-status"
            value={shipmentStatus}
            onChange={(event) => setShipmentStatus(event.target.value)}
          >
            {SHIPMENT_STATUSES.map((status) => <option key={status} value={status}>{status}</option>)}
          </select>
          <p className="shipment-status-help">This manual update will be visible to the customer in their route tracker.</p>
          {error && <p className="form-message" role="alert">{error}</p>}
          <div className="modal-actions">
            <button className="cancel-button" type="button" onClick={onClose}>Cancel</button>
            <button className="primary-button" type="submit" disabled={isUpdating || shipmentStatus === quote.shipmentStatus}>
              {isUpdating ? 'Saving…' : 'Save shipment status'} <Icon name="arrow" size={16} />
            </button>
          </div>
        </form>
      </section>
    </div>
  )
}

function RouteTrackerModal({ quote, onClose }) {
  const [departureDate, setDepartureDate] = useState(() => {
    const today = new Date()
    return today.toISOString().split('T')[0]
  })

  const transitDays = quote.transitDays || 15
  const shipmentMilestoneIndex = SHIPMENT_STATUSES.indexOf(quote.shipmentStatus) - 1
  const milestoneClass = (index) => (
    shipmentMilestoneIndex >= index
      ? 'completed'
      : shipmentMilestoneIndex + 1 === index
        ? 'active'
        : ''
  )
  const simulatedArrival = useMemo(() => {
    try {
      const dep = new Date(`${departureDate}T00:00:00`)
      if (Number.isNaN(dep.getTime())) return null
      const arr = new Date(dep.getTime() + transitDays * 24 * 60 * 60 * 1000)
      return {
        depDay: dep.toLocaleDateString(undefined, { weekday: 'long' }),
        depFormatted: dep.toLocaleDateString(undefined, { year: 'numeric', month: 'short', day: 'numeric' }),
        arrDay: arr.toLocaleDateString(undefined, { weekday: 'long' }),
        arrFormatted: arr.toLocaleDateString(undefined, { year: 'numeric', month: 'short', day: 'numeric' }),
      }
    } catch {
      return null
    }
  }, [departureDate, transitDays])

  return (
    <div className="modal-backdrop" onMouseDown={(e) => { if (e.target === e.currentTarget) onClose() }}>
      <section className="quote-modal route-tracker-modal" role="dialog" aria-modal="true" aria-labelledby="tracker-modal-title">
        <div className="modal-heading">
          <div>
            <div className="form-kicker">LIVE SHIPMENT TRACKING</div>
            <h2 id="tracker-modal-title">{quote.id} • {quote.origin} ➔ {quote.destination}</h2>
            <p className="tracker-customer-label">
              {quote.company} · {quote.cargo} · {quote.containers} container{quote.containers === 1 ? '' : 's'}
              {quote.customerEmail ? ` · ${quote.customerEmail}` : ''}
            </p>
          </div>
          <button className="icon-button" type="button" aria-label="Close dialog" onClick={onClose}><Icon name="close" size={18} /></button>
        </div>

        <section className="tracker-map-section" aria-label="Shipment route map">
          <h3>Route map</h3>
          <Suspense fallback={<div className="route-map tracker-osm-route-map map-loading">Loading map…</div>}>
            <RouteMap
              routes={[{
                route_id: quote.routeId,
                origin: quote.origin,
                destination: quote.destination,
              }]}
              selectedRouteId={quote.routeId}
              className="tracker-osm-route-map"
            />
          </Suspense>
        </section>

        <div className="tracker-summary-card">
          <div className="tracker-header-badge">
            <span className={`status-pill status-${quote.status.toLowerCase().replace(/\s+/g, '-')}`}>
              <i />{quote.status}
            </span>
            <span className="tracker-carrier-pill"><Icon name="ship" size={13} /> {quote.carrier}</span>
          </div>

          <div className="tracker-shipment-status">
            <div><span>CURRENT SHIPMENT STATUS</span><strong>{quote.shipmentStatus}</strong></div>
            <small>{quote.shipmentUpdatedAt ? `Manually updated by AMFO on ${quote.shipmentUpdatedAt}` : 'Shipment has not been booked yet.'}</small>
          </div>

          <div className="tracker-eta-hero">
            <div>
              <span className="tracker-eta-label">ESTIMATED TRANSIT DURATION</span>
              <strong className="tracker-eta-days">{transitDays} Days</strong>
              <small className="tracker-eta-sub">Schedule reliability benchmark: {quote.scheduleReliability ?? 'Not provided'}{quote.scheduleReliability == null ? '' : '%'}</small>
            </div>
            <div className="tracker-eta-arr">
              <span className="tracker-eta-label">ESTIMATED ARRIVAL (ETA)</span>
              <strong className="tracker-arr-day">{quote.etaDayOfWeek || 'Calculated on departure'}</strong>
              <small className="tracker-arr-date">{quote.etaDate || 'Pending sailing schedule'}</small>
            </div>
          </div>
        </div>

        <div className="tracker-timeline">
          <div className={`timeline-node ${milestoneClass(0)}`}>
            <div className="timeline-marker"><Icon name="check" size={12} /></div>
            <div className="timeline-info">
              <div className="timeline-top">
                <strong>Booked</strong>
              </div>
              <p>Shipment booking confirmed for {quote.company} • {quote.cargo} ({quote.containers} × 40ft container{quote.containers > 1 ? 's' : ''}).</p>
            </div>
          </div>

          <div className={`timeline-node ${milestoneClass(1)}`}>
            <div className="timeline-marker"><Icon name="compass" size={12} /></div>
            <div className="timeline-info">
              <div className="timeline-top">
                <strong>Departed origin port: {quote.originPort}</strong>
              </div>
              <p>Carrier: {quote.carrier} • Departure frequency: {quote.serviceFrequency}</p>
            </div>
          </div>

          <div className={`timeline-node ${milestoneClass(2)}`}>
            <div className="timeline-marker"><Icon name="ship" size={12} /></div>
            <div className="timeline-info">
              <div className="timeline-top">
                <strong>In transit</strong>
                <span className="timeline-date">{quote.distanceNm.toLocaleString()} nautical miles</span>
              </div>
              <p>Transshipments: {quote.transshipments} {quote.transshipments === 1 ? 'stop' : 'stops'} {quote.viaPorts.length ? `(via ${quote.viaPorts.join(', ')})` : quote.transshipments === 0 ? '(direct corridor)' : '(port details not provided)'} • Est. CO₂: {quote.estimatedCo2 == null ? 'Not provided' : `${quote.estimatedCo2} kg/FEU`}</p>
            </div>
          </div>

          <div className={`timeline-node ${milestoneClass(3)}`}>
            <div className="timeline-marker"><Icon name="clock" size={12} /></div>
            <div className="timeline-info">
              <div className="timeline-top">
                <strong>Arrived at destination port: {quote.destinationPort}</strong>
              </div>
              <p>Destination: {quote.destination}. Estimated arrival: {quote.etaDayOfWeek}, {quote.etaDate}.</p>
            </div>
          </div>

          <div className={`timeline-node ${milestoneClass(4)}`}>
            <div className="timeline-marker"><Icon name="check" size={12} /></div>
            <div className="timeline-info">
              <div className="timeline-top">
                <strong>Delivered</strong>
              </div>
              <p>Delivery completion will be shown after the shipment status is updated.</p>
            </div>
          </div>
        </div>

        <div className="tracker-simulator">
          <div className="simulator-header">
            <Icon name="clock" size={14} />
            <strong>Custom Departure & Arrival Calculator</strong>
          </div>
          <div className="simulator-controls">
            <label htmlFor="sim-dep-date">Simulate Departure Date:</label>
            <input
              id="sim-dep-date"
              type="date"
              value={departureDate}
              onChange={(e) => setDepartureDate(e.target.value)}
            />
          </div>
          {simulatedArrival && (
            <div className="simulator-result">
              <span>Departs: <strong>{simulatedArrival.depDay}, {simulatedArrival.depFormatted}</strong></span>
              <Icon name="arrow" size={14} />
              <span>Arrives: <strong>{simulatedArrival.arrDay}, {simulatedArrival.arrFormatted}</strong> ({transitDays} days transit)</span>
            </div>
          )}
        </div>

        <div className="modal-actions">
          <button className="primary-button" type="button" onClick={onClose}>Close Tracker</button>
        </div>
      </section>
    </div>
  )
}

function CustomerPortal({ user, onLogout, onProfileUpdate, authNotice }) {
  const [routes, setRoutes] = useState([])
  const [quotes, setQuotes] = useState([])
  const [createdQuoteForPdf, setCreatedQuoteForPdf] = useState(null)
  const [hasLoadedQuotes, setHasLoadedQuotes] = useState(false)
  const [dataError, setDataError] = useState('')
  const [showQuoteForm, setShowQuoteForm] = useState(false)
  const [selectedRouteId, setSelectedRouteId] = useState('')
  const [originFilter, setOriginFilter] = useState('')
  const [destinationFilter, setDestinationFilter] = useState('')
  const [routeSort, setRouteSort] = useState('recommended')
  const [routeResultPage, setRouteResultPage] = useState(0)
  const [hasSearchedRoutes, setHasSearchedRoutes] = useState(false)
  const [activeRouteId, setActiveRouteId] = useState('')
  const [quoteQuery, setQuoteQuery] = useState('')
  const [quoteStatusFilter, setQuoteStatusFilter] = useState('All statuses')
  const [trackingQuote, setTrackingQuote] = useState(null)
  const [showProfileEditor, setShowProfileEditor] = useState(false)
  const customerPageStorageKey = `amfo.customer-page.${user.email.toLowerCase()}`
  const createdQuoteStorageKey = `amfo.customer-created-quote.${user.email.toLowerCase()}`
  const [activePage, setActivePage] = useState(() => {
    const savedPage = window.sessionStorage.getItem(customerPageStorageKey)
    return ['dashboard', 'tracking', 'profile', 'support', 'feedback', 'quotation-success'].includes(savedPage)
      ? savedPage
      : 'dashboard'
  })
  const [isLoggingOut, setIsLoggingOut] = useState(false)
  const [logoutError, setLogoutError] = useState('')
  const [isRefreshing, setIsRefreshing] = useState(false)
  const [quoteActionError, setQuoteActionError] = useState('')
  const [quoteActionMessage, setQuoteActionMessage] = useState('')
  const [activeQuoteActionId, setActiveQuoteActionId] = useState(null)
  const [comparisonQuoteId, setComparisonQuoteId] = useState(null)
  useEffect(() => {
    window.sessionStorage.setItem(customerPageStorageKey, activePage)
  }, [activePage, customerPageStorageKey])

  const displayName = user.full_name || user.email.split('@')[0]
  const [currentDateTime] = useState(() => new Date())
  const welcome = getTimeBasedWelcome(currentDateTime)
  const currentDay = currentDateTime.toLocaleDateString('en-US', { weekday: 'long' })
  const currentDate = currentDateTime.toLocaleDateString('en-US', { month: 'long', day: 'numeric', year: 'numeric' })
  const pageTitle = activePage === 'tracking'
    ? 'Live Tracking'
    : activePage === 'quotation-success'
      ? 'Quotation confirmed'
    : activePage === 'profile'
      ? 'My profile'
      : activePage === 'support'
        ? 'Support'
        : activePage === 'feedback'
          ? 'Feedback'
          : 'Dashboard'
  const savedCreatedQuoteId = window.sessionStorage.getItem(createdQuoteStorageKey)
  const confirmationQuote = createdQuoteForPdf || quotes.find(
    (quote) => String(quote.rawId) === savedCreatedQuoteId,
  )

  const refreshData = useCallback(async () => {
    setIsRefreshing(true)
    setDataError('')
    const results = await Promise.allSettled([
      apiRequest('/api/routes'),
      apiRequest('/api/quotations'),
    ])
    if (results[0].status === 'fulfilled') {
      setRoutes(results[0].value.routes)
    }
    if (results[1].status === 'fulfilled') {
      setQuotes(results[1].value.quotations.map(quoteFromApi))
    }
    const errors = results
      .filter((result) => result.status === 'rejected')
      .map((result) => result.reason.message)
    if (errors.length) setDataError(errors.join(' '))
    setHasLoadedQuotes(true)
    setIsRefreshing(false)
  }, [])

  useEffect(() => {
    let active = true
    Promise.allSettled([
      apiRequest('/api/routes'),
      apiRequest('/api/quotations'),
    ]).then((results) => {
      if (!active) return
      if (results[0].status === 'fulfilled') setRoutes(results[0].value.routes)
      else setDataError(results[0].reason.message)
      if (results[1].status === 'fulfilled') {
        setQuotes(results[1].value.quotations.map(quoteFromApi))
      } else {
        setDataError((current) => [current, results[1].reason.message].filter(Boolean).join(' '))
      }
      setHasLoadedQuotes(true)
    })
    return () => { active = false }
  }, [])

  const routeOrigins = useMemo(
    () => [...new Set(routes.map((route) => route.origin))].sort(),
    [routes],
  )
  const normalizedOriginFilter = originFilter.trim().toLowerCase()
  const normalizedDestinationFilter = destinationFilter.trim().toLowerCase()
  const routeDestinations = useMemo(
    () => [...new Set(routes
      .filter((route) => !normalizedOriginFilter || route.origin.toLowerCase().includes(normalizedOriginFilter))
      .map((route) => route.destination))].sort(),
    [routes, normalizedOriginFilter],
  )
  const matchingRoutes = useMemo(
    () => {
      if (!normalizedOriginFilter || !normalizedDestinationFilter) return []

      const sortValue = (route) => {
        if (routeSort === 'price') {
          return Number.isFinite(route.selling_price_per_container_usd)
            ? route.selling_price_per_container_usd
            : Number.POSITIVE_INFINITY
        }
        if (routeSort === 'transit') {
          return Number.isFinite(route.transit_days)
            ? route.transit_days
            : Number.POSITIVE_INFINITY
        }
        return Number.isFinite(route.recommendation_rank)
          ? route.recommendation_rank
          : Number.POSITIVE_INFINITY
      }

      return routes.filter((route) =>
        route.origin.toLowerCase().includes(normalizedOriginFilter) &&
        route.destination.toLowerCase().includes(normalizedDestinationFilter)
      ).sort((left, right) => (
        sortValue(left) - sortValue(right)
        || left.route_id.localeCompare(right.route_id)
      ))
    },
    [routes, normalizedOriginFilter, normalizedDestinationFilter, routeSort],
  )
  const matchingRouteGroups = useMemo(() => {
    const groups = new Map()
    matchingRoutes.forEach((route) => {
      const key = JSON.stringify([
        route.origin.trim().toLowerCase(),
        route.destination.trim().toLowerCase(),
      ])
      const group = groups.get(key)
      if (group) {
        group.routes.push(route)
      } else {
        groups.set(key, {
          key,
          origin: route.origin,
          destination: route.destination,
          routes: [route],
        })
      }
    })
    return [...groups.values()]
  }, [matchingRoutes])
  const routeResultPageCount = Math.ceil(
    matchingRouteGroups.length / ROUTE_RESULT_PAGE_SIZE,
  )
  const visibleRouteGroups = useMemo(
    () => matchingRouteGroups.slice(
      routeResultPage * ROUTE_RESULT_PAGE_SIZE,
      (routeResultPage + 1) * ROUTE_RESULT_PAGE_SIZE,
    ),
    [matchingRouteGroups, routeResultPage],
  )
  const visibleMatchingRoutes = useMemo(
    () => visibleRouteGroups.flatMap((group) => group.routes),
    [visibleRouteGroups],
  )
  const activeRoute = hasSearchedRoutes
    ? matchingRoutes.find((route) => route.route_id === activeRouteId)
    : null
  const filteredQuotes = useMemo(() => {
    return quotes.filter((q) => {
      const matchesText = `${q.id} ${q.routeId} ${q.route} ${q.cargo} ${q.hsCode} ${q.customsStatus} ${q.canonicalStatus} ${q.shipmentStatus} ${q.adminComment} ${q.dayOfWeek} ${q.date}`
        .toLowerCase()
        .includes(quoteQuery.trim().toLowerCase())
      const matchesStatus = quoteStatusFilter === 'All statuses'
        || (quoteStatusFilter === 'Changed'
          ? q.priceChanged || q.marginChanged || q.weatherChanged
          : quoteStatusFilter === 'Needs attention'
            ? ['REVISION_REQUIRED', 'CHANGES_REQUESTED'].includes(q.canonicalStatus)
              || ['WARNING', 'RESTRICTED'].includes(q.customsStatusCode)
              || q.priceChanged
              || q.weatherChanged
            : quoteStatusFilter.startsWith('Customs: ')
              ? q.customsStatusCode === quoteStatusFilter.slice('Customs: '.length)
              : quoteStatusFilter.startsWith('Shipment: ')
                ? q.shipmentStatus === quoteStatusFilter.slice('Shipment: '.length)
                : q.status === quoteStatusFilter)
      return matchesText && matchesStatus
    })
  }, [quotes, quoteQuery, quoteStatusFilter])
  const revisionCount = useMemo(
    () => quotes.filter((quote) => ['REVISION_REQUIRED', 'CHANGES_REQUESTED'].includes(quote.canonicalStatus)).length,
    [quotes],
  )
  const activeRouteWeatherRisk = activeRoute
    ? getRouteWeatherRisk(activeRoute)
    : null

  function returnToDashboard() {
    setActivePage('dashboard')
    window.sessionStorage.removeItem(createdQuoteStorageKey)
    setCreatedQuoteForPdf(null)
    setShowQuoteForm(false)
    setSelectedRouteId('')
    setOriginFilter('')
    setDestinationFilter('')
    setRouteResultPage(0)
    setActiveRouteId('')
    setQuoteQuery('')
    setQuoteStatusFilter('All statuses')
    setTrackingQuote(null)
    window.scrollTo({ top: 0, behavior: 'smooth' })
  }

  async function signOut() {
    setIsLoggingOut(true)
    setLogoutError('')
    try {
      await onLogout()
    } catch (error) {
      setLogoutError(error.message)
    } finally {
      setIsLoggingOut(false)
    }
  }

  async function requestQuote(form) {
    const result = await apiRequest('/api/quotations', {
      method: 'POST',
      body: JSON.stringify({
        route_id: form.route_id,
        cargo_type: form.cargo_type,
        cargo_source: form.cargo_source,
        cargo_verification_id: form.cargo_verification_id
          ? Number(form.cargo_verification_id)
          : null,
        hs_code: form.hs_code.trim() || null,
        containers: Number(form.containers),
      }),
    })
    const newQuote = quoteFromApi(result)
    setQuotes((current) => [newQuote, ...current])
    setCreatedQuoteForPdf(newQuote)
    window.sessionStorage.setItem(createdQuoteStorageKey, String(newQuote.rawId))
    setActivePage('quotation-success')
    setShowQuoteForm(false)
    setQuoteActionError('')
    try {
      await uploadSupportingDocuments(result.id, form.supportingFiles)
    } catch (uploadError) {
      setQuoteActionError(
        `Quotation ${newQuote.id} was created, but a supporting document could not be uploaded. Open its Supporting documents section to upload the missing file. ${uploadError.message}`,
      )
    }
  }

  async function recheckCustomerQuote(quoteRawId) {
    setQuoteActionError('')
    setQuoteActionMessage('')
    setActiveQuoteActionId(quoteRawId)
    try {
      const result = await apiRequest(`/api/quotations/${quoteRawId}/recheck`, {
        method: 'POST',
      })
      const updated = quoteFromApi(result.quotation)
      setQuotes((current) => current.map((quote) => (
        quote.rawId === quoteRawId ? updated : quote
      )))
      setComparisonQuoteId(quoteRawId)
      setQuoteActionMessage(
        updated.priceChanged || updated.weatherChanged
          ? 'Changes detected. Review the latest price/weather, then resubmit.'
          : 'No price or weather changes detected.',
      )
    } catch (error) {
      setQuoteActionError(error.message)
    } finally {
      setActiveQuoteActionId(null)
    }
  }

  async function resubmitCustomerQuote(quoteRawId, revisionPayload = { action: 'ACCEPT' }) {
    setQuoteActionError('')
    setQuoteActionMessage('')
    setActiveQuoteActionId(quoteRawId)
    try {
      const result = await apiRequest(`/api/quotations/${quoteRawId}/respond`, {
        method: 'POST',
        body: JSON.stringify(revisionPayload),
      })
      const newQuote = quoteFromApi(result.quotation)
      setQuotes((current) => current.map((quote) => quote.rawId === quoteRawId ? newQuote : quote))
      setComparisonQuoteId(null)
      setQuoteActionMessage(result.message)
    } catch (error) {
      setQuoteActionError(error.message)
    } finally {
      setActiveQuoteActionId(null)
    }
  }

  async function cancelCustomerQuote(quoteRawId) {
    if (!window.confirm('Cancel this quotation without penalty?')) return
    setQuoteActionError('')
    setActiveQuoteActionId(quoteRawId)
    try {
      const result = await apiRequest(`/api/quotations/${quoteRawId}/respond`, {
        method: 'POST',
        body: JSON.stringify({ action: 'CANCEL' }),
      })
      const updated = quoteFromApi(result.quotation)
      setQuotes((current) => current.map((quote) => quote.rawId === quoteRawId ? updated : quote))
      setQuoteActionMessage(result.message)
    } catch (error) {
      setQuoteActionError(error.message)
    } finally {
      setActiveQuoteActionId(null)
    }
  }

  async function recheckAllCustomerQuotes() {
    setQuoteActionError('')
    setQuoteActionMessage('')
    setActiveQuoteActionId('all')
    try {
      const result = await apiRequest('/api/quotations/recheck-all', {
        method: 'POST',
      })
      const changedQuotes = result.changed_quotations.map(quoteFromApi)
      const changedIds = new Set(changedQuotes.map((quote) => quote.rawId))
      setQuotes((current) => current.map((quote) => {
        const changed = changedQuotes.find((item) => item.rawId === quote.rawId)
        return changed || quote
      }))
      setQuoteActionMessage(
        result.changed_count
          ? `${result.changed_count} unbooked quotation${result.changed_count === 1 ? '' : 's'} changed. Review and resubmit before booking. ${result.skipped_count} booked or past quotation${result.skipped_count === 1 ? ' was' : 's were'} left unchanged.`
          : `All ${result.unchanged_count} unbooked quotation${result.unchanged_count === 1 ? '' : 's'} are unchanged. ${result.skipped_count} booked or past quotation${result.skipped_count === 1 ? ' was' : 's were'} left unchanged.`,
      )
      if (changedIds.size) setQuoteStatusFilter('Changed')
      setComparisonQuoteId(changedQuotes[0]?.rawId || null)
    } catch (error) {
      setQuoteActionError(error.message)
    } finally {
      setActiveQuoteActionId(null)
    }
  }

  return (
    <div className="customer-shell">
      <aside className="customer-sidebar">
        <div className="customer-sidebar-brand">
          <Brand />
          <span className="customer-portal-label">CUSTOMER PORTAL</span>
        </div>
        <span className="customer-sidebar-label">WORKSPACE</span>
        <nav className="customer-nav" aria-label="Customer navigation">
          <button className={activePage === 'dashboard' ? 'active' : ''} type="button" aria-label="Dashboard" title="Dashboard" aria-current={activePage === 'dashboard' ? 'page' : undefined} onClick={returnToDashboard}><Icon name="grid" size={18} /><span>Dashboard</span></button>
          <button className={activePage === 'tracking' ? 'active' : ''} type="button" aria-label="Live Tracking" title="Live Tracking" aria-current={activePage === 'tracking' ? 'page' : undefined} onClick={() => { setActivePage('tracking'); window.scrollTo({ top: 0, behavior: 'smooth' }) }}><Icon name="compass" size={18} /><span>Live Tracking</span>{revisionCount > 0 && <b className="nav-badge">{revisionCount}</b>}</button>
          <button className={activePage === 'profile' ? 'active' : ''} type="button" aria-label="Profile" title="Profile" aria-current={activePage === 'profile' ? 'page' : undefined} onClick={() => { setActivePage('profile'); window.scrollTo({ top: 0, behavior: 'smooth' }) }}><Icon name="users" size={18} /><span>Profile</span></button>
          <button className={activePage === 'feedback' ? 'active' : ''} type="button" aria-label="Feedback" title="Feedback" aria-current={activePage === 'feedback' ? 'page' : undefined} onClick={() => { setActivePage('feedback'); window.scrollTo({ top: 0, behavior: 'smooth' }) }}><Icon name="mail" size={18} /><span>Feedback</span></button>
          <button className={activePage === 'support' ? 'active' : ''} type="button" aria-label="Support" title="Support" aria-current={activePage === 'support' ? 'page' : undefined} onClick={() => { setActivePage('support'); window.scrollTo({ top: 0, behavior: 'smooth' }) }}><Icon name="mail" size={18} /><span>Support</span></button>
        </nav>
        <div className="customer-sidebar-footer">
          <div className="customer-sidebar-user">
            <div className="customer-account-avatar" aria-hidden="true">{displayName.trim().split(/\s+/).slice(0, 2).map((part) => part[0]).join('').toUpperCase()}</div>
            <span><strong>{displayName}</strong><small>{user.email}</small></span>
          </div>
          <button className="exit-button signout-button" type="button" onClick={signOut} aria-label="Sign out" title="Sign out" disabled={isLoggingOut}>
            <Icon name="logout" size={16} /><span>{isLoggingOut ? 'Signing out' : 'Sign out'}</span>
          </button>
        </div>
      </aside>
      <div className="customer-main-area">
        <header className="customer-topbar">
          <div className="customer-page-heading">
            <span>AMFO CUSTOMER PORTAL</span>
            <h1>{pageTitle}</h1>
          </div>
          <div className="customer-toolbar-actions">
            <time className="topbar-date customer-topbar-date" dateTime={currentDateTime.toISOString().split('T')[0]}>
              <span>{currentDay}, {currentDate}</span>
            </time>
            <button className="secondary-button refresh-button" type="button" onClick={refreshData} disabled={isRefreshing}>
              <Icon name="refresh" size={15} /> {isRefreshing ? 'Refreshing…' : 'Refresh'}
            </button>
            <NotificationBell />
          </div>
        </header>
        <main className="customer-content">
        {activePage === 'quotation-success' ? (
          confirmationQuote
            ? <section className="quotation-success-page" aria-labelledby="quotation-success-title">
              <div className="quotation-success-card">
                <span className="quotation-success-icon"><Icon name="check" size={30} /></span>
                <div className="form-kicker">QUOTATION SUBMITTED</div>
                <h1 id="quotation-success-title">Thank you, {displayName.trim().split(/\s+/)[0]}!</h1>
                <p className="quotation-success-message">Your quotation request was created successfully.</p>
                <div className="quotation-success-reference">
                  <span>Quotation reference</span>
                  <strong>{confirmationQuote.id}</strong>
                </div>
                <p className="quotation-success-detail">
                  Your shipment details are saved. You can review its status and documents in Live Tracking.
                </p>
                {quoteActionError && <p className="quote-error" role="alert">{quoteActionError}</p>}
                <div className="quotation-success-actions">
                  <button
                    type="button"
                    className="secondary-button"
                    onClick={() => {
                      window.sessionStorage.removeItem(createdQuoteStorageKey)
                      setCreatedQuoteForPdf(null)
                      setActivePage('dashboard')
                      window.scrollTo({ top: 0, behavior: 'smooth' })
                    }}
                  >
                    Back
                  </button>
                  <button
                    type="button"
                    className="download-pdf-button"
                    onClick={() => downloadQuotationPdf(
                      confirmationQuote,
                      routes.find((route) => route.route_id === confirmationQuote.routeId),
                    )}
                  >
                    <Icon name="download" size={14} /> Download PDF
                  </button>
                  <button
                    type="button"
                    className="primary-button"
                    onClick={() => {
                      setQuoteQuery(confirmationQuote.id)
                      setQuoteStatusFilter('All statuses')
                      window.sessionStorage.removeItem(createdQuoteStorageKey)
                      setCreatedQuoteForPdf(null)
                      setActivePage('tracking')
                      window.scrollTo({ top: 0, behavior: 'smooth' })
                    }}
                  >
                    Next: Live Tracking <Icon name="arrow" size={16} />
                  </button>
                </div>
              </div>
            </section>
            : hasLoadedQuotes
              ? <section className="quotation-success-page">
                <div className="quotation-success-card">
                  <div className="form-kicker">QUOTATION DETAILS</div>
                  <h1>Confirmation unavailable</h1>
                  <p className="quotation-success-detail">This quotation could not be loaded. Return to your dashboard to continue.</p>
                  <div className="quotation-success-actions">
                    <button type="button" className="primary-button" onClick={returnToDashboard}>Back to Dashboard</button>
                  </div>
                </div>
              </section>
              : <p className="quotation-success-loading" role="status">Loading your quotation confirmation…</p>
        ) : <>
        {authNotice && <p className="account-notice" role="status">{authNotice}</p>}
        {activePage === 'dashboard' && <section className="customer-welcome">
          <div><div className="form-kicker">AMFO CUSTOMER ACCOUNT</div><h1>{welcome.greeting}, {displayName.split(' ')[0]}</h1><p>{welcome.message} Explore shipping lanes and manage your freight requests.</p></div>
          <button className="primary-button" type="button" onClick={() => document.getElementById('shipping-route-workflow')?.scrollIntoView({ behavior: 'smooth' })} disabled={!routes.length}><Icon name="plus" size={17} /> Start a shipment</button>
        </section>}
        {logoutError && <p className="logout-error" role="alert">{logoutError}</p>}
        {dataError && <p className="logout-error" role="alert">{dataError}</p>}
        {activePage === 'profile' ? <>
          <section className="customer-account-card">
            <span className="customer-account-icon"><Icon name="users" size={20} /></span>
            <div><span className="customer-card-label">SIGNED IN AS</span><strong>{user.full_name || 'Customer'}</strong><small>{user.email}</small></div>
            <span className="customer-account-status"><i /> Customer account</span>
          </section>

          <section className="customer-profile-section">
            <div className="customer-section-heading"><div><div className="form-kicker">YOUR ACCOUNT</div><h2>Profile details</h2><p>Your contact and delivery information.</p></div><button className="secondary-button profile-edit-button" type="button" onClick={() => setShowProfileEditor(true)}>Edit profile</button></div>
            <div className="profile-details-grid">
              <div><span>Organization</span><strong>{user.organization || 'Not provided'}</strong></div>
              <div><span>Pronouns</span><strong>{user.pronouns || 'Not provided'}</strong></div>
              <div><span>Designation</span><strong>{user.designation || 'Not provided'}</strong></div>
              <div><span>Phone</span><strong>{user.phone || 'Not provided'}</strong></div>
              <div><span>Country</span><strong>{user.country || 'Not provided'}</strong></div>
              <div><span>State / province</span><strong>{user.state || 'Not provided'}</strong></div>
              <div><span>Postal / ZIP code</span><strong>{user.pincode || 'Not provided'}</strong></div>
              <div className="profile-address"><span>Address</span><strong>{user.address || 'Not provided'}</strong></div>
            </div>
          </section>
        </> : activePage === 'feedback' ? <FeedbackPage /> : activePage === 'support' ? <SupportPage /> : <>
        {activePage === 'dashboard' && <>
        <section className="customer-insights" aria-label="Account and shipping overview">
          <article><span>My quotations</span><strong>{quotes.length}</strong><small>Total requests submitted</small></article>
          <article><span>Awaiting review</span><strong>{quotes.filter((quote) => quote.status === 'Pending' || quote.status === 'In Review').length}</strong><small>Pending or in review</small></article>
          <article><span>Approved</span><strong>{quotes.filter((quote) => quote.status === 'Approved' || quote.status === 'Verified').length}</strong><small>Approved or verified requests</small></article>
          <article><span>Total routes</span><strong>{routes.length.toLocaleString()}</strong><small>Available route options to compare</small></article>
        </section>

        <section className="customer-section" id="shipping-route-workflow">
          <div className="customer-section-heading">
            <div>
              <div className="form-kicker">PLAN YOUR SHIPMENT</div>
              <h2>Available shipping routes</h2>
              <p>Search a shipping lane once, then compare its recommended route and alternatives.</p>
            </div>

            <span className="route-total">
              {hasSearchedRoutes
                ? `${matchingRouteGroups.length} lane${matchingRouteGroups.length === 1 ? '' : 's'} · ${matchingRoutes.length} option${matchingRoutes.length === 1 ? '' : 's'}`
                : 'Enter both places, then analyze'}
            </span>
          </div>

          <div className="customer-search-toolbar">
            <label className="route-filter">
              <span>Origin</span>
              <input
                type="text"
                list="customer-origin-options"
                placeholder="Type an origin..."
                aria-label="Origin"
                value={originFilter}
                onChange={(event) => {
                  setOriginFilter(event.target.value)
                  setDestinationFilter('')
                  setRouteResultPage(0)
                  setActiveRouteId('')
                  setShowQuoteForm(false)
                  setHasSearchedRoutes(false)
                }}
              />
              <datalist id="customer-origin-options">{routeOrigins.map((origin) => <option key={origin} value={origin} />)}</datalist>
            </label>
            <label className="route-filter">
              <span>Destination</span>
              <input
                type="text"
                list="customer-destination-options"
                placeholder="Type a destination..."
                aria-label="Destination"
                value={destinationFilter}
                onChange={(event) => {
                  setDestinationFilter(event.target.value)
                  setRouteResultPage(0)
                  setActiveRouteId('')
                  setShowQuoteForm(false)
                  setHasSearchedRoutes(false)
                }}
              />
              <datalist id="customer-destination-options">{routeDestinations.map((destination) => <option key={destination} value={destination} />)}</datalist>
            </label>
          </div>

          <div className="customer-route-search-actions">
            <button
              className="primary-button"
              type="button"
              disabled={!normalizedOriginFilter || !normalizedDestinationFilter || !routes.length}
              onClick={() => {
                setHasSearchedRoutes(true)
                setRouteResultPage(0)
                setActiveRouteId('')
                setShowQuoteForm(false)
              }}
            >
              <Icon name="search" size={15} /> Analyze routes
            </button>
          </div>

          {hasSearchedRoutes && matchingRoutes.length > 1 && (
            <div className="customer-route-result-controls">
              <span>
                {matchingRouteGroups.length > ROUTE_RESULT_PAGE_SIZE
                  ? `Showing lanes ${routeResultPage * ROUTE_RESULT_PAGE_SIZE + 1}–${Math.min(
                    (routeResultPage + 1) * ROUTE_RESULT_PAGE_SIZE,
                    matchingRouteGroups.length,
                  )} of ${matchingRouteGroups.length}`
                  : `${matchingRoutes.length} route option${matchingRoutes.length === 1 ? '' : 's'} across ${matchingRouteGroups.length} lane${matchingRouteGroups.length === 1 ? '' : 's'}`}
              </span>
              <label className="customer-route-sort">
                <span>Sort by</span>
                <select
                  aria-label="Sort routes by"
                  value={routeSort}
                  onChange={(event) => {
                    setRouteSort(event.target.value)
                    setRouteResultPage(0)
                    setActiveRouteId('')
                    setShowQuoteForm(false)
                  }}
                >
                  <option value="recommended">Recommended</option>
                  <option value="price">Lowest price</option>
                  <option value="transit">Shortest transit</option>
                </select>
              </label>
            </div>
          )}

          <div className="customer-route-results" aria-label="Matching routes grouped by shipping lane">
            {!routes.length
              ? <p className="customer-empty">Loading route catalog…</p>
              : !hasSearchedRoutes
                ? <p className="customer-empty">Enter an origin and destination, then select Analyze routes.</p>
              : matchingRouteGroups.length
                ? visibleRouteGroups.map((group) => (
                  <section className="customer-route-group" key={group.key} aria-label={`${group.origin} to ${group.destination} route options`}>
                    <div className="customer-route-group-heading">
                      <strong>{group.origin} <i>→</i> {group.destination}</strong>
                      <span>{group.routes.length} option{group.routes.length === 1 ? '' : 's'}</span>
                    </div>
                    {group.routes.map((route) => {
                      const weatherRisk = getRouteWeatherRisk(route)
                      const recommendationLabel = getRouteRecommendationLabel(route)
                      return (
                        <button
                          className={`customer-route-option${activeRouteId === route.route_id ? ' active' : ''}`}
                          key={route.route_id}
                          type="button"
                          aria-pressed={activeRouteId === route.route_id}
                          aria-label={`Select ${route.route_id}, ${recommendationLabel} route`}
                          onClick={() => {
                            setActiveRouteId(route.route_id)
                            setShowQuoteForm(false)
                          }}
                        >
                          <span>
                            <strong>{route.route_id}</strong>
                            <small>{route.transit_days} days · {route.distance_nm.toLocaleString()} nm · {route.transshipments === 0 ? 'Direct' : `${route.transshipments} transshipment${route.transshipments === 1 ? '' : 's'}`}</small>
                            <span className={`route-option-rank route-option-rank-${recommendationLabel.toLowerCase()}`}>
                              {recommendationLabel}
                            </span>
                            <span className={`route-option-weather route-weather-${weatherRisk.className}`}>
                              Weather risk · {weatherRisk.label}
                            </span>
                          </span>
                          <span className="route-option-price">
                            {route.selling_price_per_container_usd != null
                              ? formatUsd(route.selling_price_per_container_usd)
                              : 'Pricing unavailable'}
                            <small>{route.pricing_status === 'success' ? '/ container' : 'Not quotable'}</small>
                          </span>
                        </button>
                      )
                    })}
                  </section>
                ))
                : <p className="customer-empty">Route unavailable from “{originFilter.trim()}” to “{destinationFilter.trim()}”.</p>}
          </div>

          {hasSearchedRoutes && routeResultPageCount > 1 && (
            <nav className="customer-route-pagination" aria-label="Route result pages">
              <button
                type="button"
                disabled={routeResultPage === 0}
                onClick={() => {
                  setRouteResultPage((page) => page - 1)
                  setActiveRouteId('')
                  setShowQuoteForm(false)
                }}
              >
                Previous
              </button>
              <span>Page {routeResultPage + 1} of {routeResultPageCount}</span>
              <button
                type="button"
                disabled={routeResultPage + 1 >= routeResultPageCount}
                onClick={() => {
                  setRouteResultPage((page) => page + 1)
                  setActiveRouteId('')
                  setShowQuoteForm(false)
                }}
              >
                Next
              </button>
            </nav>
          )}

          {hasSearchedRoutes && visibleMatchingRoutes.length > 0 && (
            <Suspense fallback={<div className="route-map customer-osm-route-map map-loading">Loading map…</div>}>
              <RouteMap
                routes={visibleMatchingRoutes}
                selectedRouteId={activeRouteId}
                className="customer-osm-route-map"
              />
            </Suspense>
          )}

          {activeRoute && <article className="customer-route-card customer-route-detail">
            <div className="customer-route-top">
              <span className="route-symbol"><Icon name="ship" size={17} /></span>
              <span className="route-id">{activeRoute.route_id}</span>
              <span className={`route-recommendation route-recommendation-${getRouteRecommendationLabel(activeRoute).toLowerCase()}`}>
                {getRouteRecommendationLabel(activeRoute)}
              </span>
            </div>
            <h3>{activeRoute.origin} <span>→</span> {activeRoute.destination}</h3>
            {(activeRoute.origin_port || activeRoute.destination_port) && (
              <p className="customer-route-ports">
                {activeRoute.origin_port || activeRoute.origin}
                <Icon name="arrow" size={13} />
                {activeRoute.destination_port || activeRoute.destination}
              </p>
            )}
            <div className="customer-route-facts">
              <span><strong>{activeRoute.transit_days} days</strong><small>Estimated transit</small></span>
              <span><strong>{activeRoute.distance_nm.toLocaleString()} nm</strong><small>Distance</small></span>
              <span><strong>{activeRoute.transshipments}</strong><small>Transshipments</small></span>
              <span className={`customer-weather-fact route-weather-${activeRouteWeatherRisk.className}`}><strong>{activeRouteWeatherRisk.label}</strong><small>Weather risk</small></span>
            </div>
            <div className="customer-route-price">
              <strong>
                {activeRoute.pricing_status === 'success'
                  ? <>{formatUsd(activeRoute.selling_price_per_container_usd)} <small>/ 40ft container</small></>
                  : 'Pricing unavailable'}
              </strong>
              <span>{activeRoute.pricing_status === 'success' ? 'Estimated selling price' : 'This route cannot be quoted yet'}</span>
            </div>
            <PricingBreakdown quote={activeRoute} customerView />
            <WeatherBreakdown quote={activeRoute} />
            <p className="customer-route-via"><b>Route type:</b> {activeRoute.route_type} • <b>Carrier:</b> {activeRoute.carrier || 'Not provided'} • <b>Via:</b> {activeRoute.via_ports.join(', ') || (activeRoute.transshipments === 0 ? 'Direct' : 'Not provided')}</p>
            <button
              className="customer-route-action"
              type="button"
              disabled={activeRoute.pricing_status !== 'success'}
              onClick={() => { setSelectedRouteId(activeRoute.route_id); setShowQuoteForm(true) }}
            >
              {activeRoute.pricing_status === 'success' ? 'Continue with this route' : 'Pricing unavailable'}
              {activeRoute.pricing_status === 'success' && <Icon name="arrow" size={14} />}
            </button>
          </article>}
          {showQuoteForm && activeRoute && (
            <QuotationDialog
              routes={routes}
              defaultRouteId={selectedRouteId}
              inline
              onClose={() => setShowQuoteForm(false)}
              onSubmit={requestQuote}
            />
          )}
        </section>
        </>}

        {activePage === 'tracking' && <>
        <section className="customer-welcome customer-page-welcome">
          <div><div className="form-kicker">SHIPMENT OVERVIEW</div><h1>Track your shipments</h1><p>Review quotation decisions, shipment status, and estimated arrival details in one place.</p></div>
        </section>
        {revisionCount > 0 && (
          <section className="revision-alert-banner" role="alert">
            <div>
              <strong>{revisionCount} quotation{revisionCount === 1 ? '' : 's'} require your review</strong>
              <p>The admin has updated prices, weather, or route terms.</p>
            </div>
            <button type="button" onClick={() => setQuoteStatusFilter('In Review')}>Review changes</button>
          </section>
        )}
        <section className="customer-section customer-quotes">
          <div className="customer-section-heading">
            <div>
              <div className="form-kicker">LIVE SHIPMENT TRACKING</div>
              <h2>Your shipments & route status</h2>
              <p>View route maps, the latest shipment status, and estimated arrival for your quotations.</p>
            </div>
            <span className="route-total">{filteredQuotes.length} of {quotes.length} requests</span>
          </div>

          <button
            type="button"
            className="secondary-button"
            disabled={activeQuoteActionId === 'all'}
            onClick={recheckAllCustomerQuotes}
          >
            <Icon name="settings" size={13} /> Re-check all quotations
          </button>

          {quoteActionError && (
            <div className="customer-action-notice error" role="alert">
              <span>{quoteActionError}</span>
              <button type="button" aria-label="Dismiss error message" onClick={() => setQuoteActionError('')}><Icon name="close" size={14} /></button>
            </div>
          )}
          {quoteActionMessage && (
            <div className="customer-action-notice" role="status">
              <span>{quoteActionMessage}</span>
              <button type="button" aria-label="Dismiss notification" onClick={() => setQuoteActionMessage('')}><Icon name="close" size={14} /></button>
            </div>
          )}

          <div className="customer-search-toolbar">
            <div className="search-field customer-search-field">
              <Icon name="search" size={16} />
              <input
                type="search"
                placeholder="Search quote ID, route, cargo, HS code, or status..."
                value={quoteQuery}
                onChange={(e) => setQuoteQuery(e.target.value)}
              />
              {quoteQuery && <button className="clear-search" type="button" onClick={() => setQuoteQuery('')}>×</button>}
            </div>
            <select
              aria-label="Filter quotations by status"
              value={quoteStatusFilter}
              onChange={(e) => setQuoteStatusFilter(e.target.value)}
            >
              <option>All statuses</option>
              <option>Pending</option>
              <option>In Review</option>
              <option>Approved</option>
              <option>Rejected</option>
              <option>Resubmitted</option>
              <option>Changed</option>
              <option>Needs attention</option>
              <option>Customs: Pending Verification</option>
              <option>Customs: Valid</option>
              <option>Customs: Warning</option>
              <option>Customs: Restricted</option>
              {SHIPMENT_STATUSES.map((shipmentStatus) => (
                <option key={shipmentStatus}>Shipment: {shipmentStatus}</option>
              ))}
            </select>
          </div>

          {filteredQuotes.length
            ? <div className="customer-quote-list">{filteredQuotes.map((quote) => {
              const needsAttention = (
                ['REVISION_REQUIRED', 'CHANGES_REQUESTED'].includes(quote.canonicalStatus)
                || ['WARNING', 'RESTRICTED'].includes(quote.customsStatusCode)
                || quote.priceChanged
                || quote.weatherChanged
              )
              return <article className={`customer-quote-row${needsAttention ? ' customer-quote-needs-attention' : ''}${['REVISION_REQUIRED', 'CHANGES_REQUESTED'].includes(quote.canonicalStatus) ? ' revision-quote-row' : ''}`} key={quote.id}>
                <span className="customer-quote-id">{quote.id}<small>{quote.dayOfWeek}</small></span>
                <span>
                  <strong>{quote.route}</strong>
                  {needsAttention && <small className="workflow-attention-label">Needs attention</small>}
                  {quote.canonicalStatus === 'APPROVED' && <small className="customer-approval-success"><Icon name="check" size={13} />Quotation approved successfully</small>}
                  <small>{quote.cargo} · {quote.containers} {quote.containers > 1 ? 'containers' : 'container'} · {quote.date}</small>
                  <small>HS code: {quote.hsCode || 'Not provided'}</small>
                  <small>
                    Customs status: {quote.customsStatus}
                    {quote.customsStatusComment ? ` · ${quote.customsStatusComment}` : ''}
                  </small>
                  <small className="eta-badge">ETA: {quote.etaFull} ({quote.transitDays} days)</small>
                  <small className="shipment-state-line">Shipment: {quote.shipmentStatus}{quote.shipmentUpdatedAt ? ` · Updated ${quote.shipmentUpdatedAt}` : ''}</small>
                  <PricingBreakdown quote={quote} customerView />
                  <WeatherBreakdown quote={quote} />
                  {['APPROVED', 'RESUBMITTED'].includes(quote.canonicalStatus) && (
                    <QuotationFeedback key={quote.rawId} quote={quote} />
                  )}
                  <CustomerCustomsDocuments key={`${user.id}:${quote.rawId}`} quote={quote} />
                  {quote.adminComment && !['REVISION_REQUIRED', 'CHANGES_REQUESTED'].includes(quote.canonicalStatus) && (
                    <p className="customer-admin-message">
                      <strong>Admin message:</strong> {quote.adminComment}
                    </p>
                  )}
                  {(quote.priceChanged || quote.weatherChanged) && (
                    <p className="customer-change-message" role="alert">
                      Price or weather changed after submission. Re-check and resubmit.
                    </p>
                  )}
                  {quote.marginChanged && (
                    <p className="customer-change-message" role="alert">
                      Margin changed after submission. Review the latest target margin and selling price.
                    </p>
                  )}
                  {comparisonQuoteId === quote.rawId && (
                    <RecheckComparison quote={quote} onClose={() => setComparisonQuoteId(null)} />
                  )}
                  {['REVISION_REQUIRED', 'CHANGES_REQUESTED'].includes(quote.canonicalStatus) && (
                    <CustomerRevisionForm
                      quote={quote}
                      routes={routes}
                      isSubmitting={activeQuoteActionId === quote.rawId}
                      onSubmit={(revision) => resubmitCustomerQuote(quote.rawId, revision)}
                      onCancel={() => cancelCustomerQuote(quote.rawId)}
                    />
                  )}
                </span>
                <strong className="customer-quote-amount">{quote.amount}</strong>
                <span className={`status-pill status-${quote.status.toLowerCase().replace(/\s+/g, '-')}`}><i />{quote.status}</span>
                <span className="customer-quote-actions">
                  {quote.shipmentStatus === 'Not booked'
                    ? <button
                      type="button"
                      className="track-route-button"
                      disabled={activeQuoteActionId === quote.rawId}
                      onClick={() => recheckCustomerQuote(quote.rawId)}
                    >
                      <Icon name="settings" size={13} /> Re-check latest
                    </button>
                    : <small className="shipment-state-line">Price locked at booking</small>}
                  <button
                    type="button"
                    className="download-pdf-button"
                    aria-label={`Download quotation ${quote.id} as PDF`}
                    onClick={() => downloadQuotationPdf(quote, routes.find((route) => route.route_id === quote.routeId))}
                  >
                    <Icon name="download" size={13} /> PDF
                  </button>
                  <button
                    type="button"
                    className="track-route-button"
                    onClick={() => setTrackingQuote(quote)}
                  >
                    <Icon name="compass" size={13} /> Track Route
                  </button>
                </span>
              </article>
            })}</div>
            : <div className="customer-empty">{quoteQuery || quoteStatusFilter !== 'All statuses' ? 'No quotation requests match your search.' : 'No quotation requests yet. Start from Dashboard to find a shipping route.'}</div>}
        </section>
        </>}
        </>}
        </>}
        </main>
      </div>
      {trackingQuote && <RouteTrackerModal quote={trackingQuote} onClose={() => setTrackingQuote(null)} />}
      {showProfileEditor && <ProfileEditor user={user} onClose={() => setShowProfileEditor(false)} onSave={onProfileUpdate} />}
    </div>
  )
}

function Dashboard({ user, onLogout, onProfileUpdate, authNotice }) {
  const [quotes, setQuotes] = useState([])
  const [createdQuoteForPdf, setCreatedQuoteForPdf] = useState(null)
  const [routes, setRoutes] = useState([])
  const [pricingRecords, setPricingRecords] = useState([])
  const [weatherRecords, setWeatherRecords] = useState([])
  const [feedbackRecords, setFeedbackRecords] = useState([])
  const [customerCount, setCustomerCount] = useState(0)
  const [usersList, setUsersList] = useState([])
  const [userSearchQuery, setUserSearchQuery] = useState('')
  const [routeSearchQuery, setRouteSearchQuery] = useState('')
  const [pricingSearchQuery, setPricingSearchQuery] = useState('')
  const [weatherSearchQuery, setWeatherSearchQuery] = useState('')
  const [query, setQuery] = useState('')
  const [statusFilter, setStatusFilter] = useState('All statuses')
  const [customerFilter, setCustomerFilter] = useState('All customers')
  const [quoteTrendRange, setQuoteTrendRange] = useState('7d')
  const [quoteTrendStart, setQuoteTrendStart] = useState(() => {
    const date = new Date()
    date.setDate(date.getDate() - 6)
    return formatDateInput(date)
  })
  const [quoteTrendEnd, setQuoteTrendEnd] = useState(() => formatDateInput(new Date()))
  const [profitRange, setProfitRange] = useState('7d')
  const [profitRangeStart, setProfitRangeStart] = useState(() => {
    const date = new Date()
    date.setDate(date.getDate() - 6)
    return formatDateInput(date)
  })
  const [profitRangeEnd, setProfitRangeEnd] = useState(() => formatDateInput(new Date()))
  const [showQuoteForm, setShowQuoteForm] = useState(false)
  const [showAccountForm, setShowAccountForm] = useState(false)
  const [selectedQuote, setSelectedQuote] = useState(null)
  const [selectedShipmentQuote, setSelectedShipmentQuote] = useState(null)
  const [trackingQuote, setTrackingQuote] = useState(null)
  const [showProfileEditor, setShowProfileEditor] = useState(false)
  const adminPageStorageKey = `amfo.admin-page.${user.email.toLowerCase()}`
  const [activeNav, setActiveNav] = useState(() => {
    const savedPage = window.sessionStorage.getItem(adminPageStorageKey)
    return [
      'Dashboard',
      'Quotations',
      'Customer Details',
      'Supporting Documents',
      'Cargo Verification',
      'Routes',
      'Pricing Management',
      'Weather Management',
      'Stakeholder Feedback',
      'My profile',
    ].includes(savedPage)
      ? savedPage
      : 'Dashboard'
  })
  const [routeError, setRouteError] = useState('')
  const [quoteError, setQuoteError] = useState('')
  const [accountNotice, setAccountNotice] = useState('')
  const [logoutError, setLogoutError] = useState('')
  const [isLoggingOut, setIsLoggingOut] = useState(false)
  const [isRefreshing, setIsRefreshing] = useState(false)
  const [routeForm, setRouteForm] = useState(null)
  const [editingRouteId, setEditingRouteId] = useState('')
  const [isSavingRoute, setIsSavingRoute] = useState(false)
  const [routeNotice, setRouteNotice] = useState('')
  const [pricingForm, setPricingForm] = useState(null)
  const [editingPricingId, setEditingPricingId] = useState('')
  const [isSavingPricing, setIsSavingPricing] = useState(false)
  const [pricingError, setPricingError] = useState('')
  const [pricingNotice, setPricingNotice] = useState('')
  const [weatherForm, setWeatherForm] = useState(null)
  const [editingWeatherId, setEditingWeatherId] = useState('')
  const [isSavingWeather, setIsSavingWeather] = useState(false)
  const [weatherError, setWeatherError] = useState('')
  const [weatherNotice, setWeatherNotice] = useState('')
  const [feedbackError, setFeedbackError] = useState('')
  const [isLoadingFeedback, setIsLoadingFeedback] = useState(false)
  useEffect(() => {
    window.sessionStorage.setItem(adminPageStorageKey, activeNav)
  }, [activeNav, adminPageStorageKey])

  const [currentDateTime] = useState(() => new Date())
  const currentDay = currentDateTime.toLocaleDateString('en-US', { weekday: 'long' })
  const currentDate = currentDateTime.toLocaleDateString('en-US', { month: 'long', day: 'numeric', year: 'numeric' })
  const welcome = getTimeBasedWelcome(currentDateTime)
  const greetingKicker = 'OPERATIONS OVERVIEW'

  async function loadUsers() {
    try {
      const result = await apiRequest('/api/admin/users')
      setUsersList(result.users)
      setCustomerCount(result.users.filter((u) => u.role === 'user').length)
    } catch (err) {
      setQuoteError(err.message)
    }
  }

  const loadFeedbackRecords = useCallback(async () => {
    setFeedbackError('')
    setIsLoadingFeedback(true)
    try {
      const result = await apiRequest('/api/admin/feedback')
      setFeedbackRecords(result.feedback)
    } catch (error) {
      setFeedbackError(error.message)
    } finally {
      setIsLoadingFeedback(false)
    }
  }, [])

  const refreshData = useCallback(async () => {
    setIsRefreshing(true)
    setRouteError('')
    setQuoteError('')
    setFeedbackError('')
    const results = await Promise.allSettled([
      apiRequest('/api/routes'),
      apiRequest('/api/admin/quotations'),
      apiRequest('/api/admin/users'),
      apiRequest('/api/admin/pricing'),
      apiRequest('/api/admin/weather'),
      apiRequest('/api/admin/feedback'),
    ])
    if (results[0].status === 'fulfilled') setRoutes(results[0].value.routes)
    else setRouteError(results[0].reason.message)
    if (results[1].status === 'fulfilled') {
      setQuotes(results[1].value.quotations.map(quoteFromApi))
    } else setQuoteError(results[1].reason.message)
    if (results[2].status === 'fulfilled') {
      setUsersList(results[2].value.users)
      setCustomerCount(results[2].value.users.filter((item) => item.role === 'user').length)
    } else setQuoteError((current) => [current, results[2].reason.message].filter(Boolean).join(' '))
    if (results[3].status === 'fulfilled') setPricingRecords(results[3].value.pricing)
    else setPricingError(results[3].reason.message)
    if (results[4].status === 'fulfilled') setWeatherRecords(results[4].value.weather)
    else setWeatherError(results[4].reason.message)
    if (results[5].status === 'fulfilled') setFeedbackRecords(results[5].value.feedback)
    else setFeedbackError(results[5].reason.message)
    setIsRefreshing(false)
  }, [])

  useEffect(() => {
    let active = true
    Promise.allSettled([
      apiRequest('/api/routes'),
      apiRequest('/api/admin/quotations'),
      apiRequest('/api/admin/users'),
      apiRequest('/api/admin/pricing'),
      apiRequest('/api/admin/weather'),
      apiRequest('/api/admin/feedback'),
    ]).then((results) => {
      if (!active) return
      if (results[0].status === 'fulfilled') setRoutes(results[0].value.routes)
      else setRouteError(results[0].reason.message)
      if (results[1].status === 'fulfilled') {
        setQuotes(results[1].value.quotations.map(quoteFromApi))
      } else setQuoteError(results[1].reason.message)
      if (results[2].status === 'fulfilled') {
        setUsersList(results[2].value.users)
        setCustomerCount(results[2].value.users.filter((item) => item.role === 'user').length)
      } else {
        setQuoteError((current) => [current, results[2].reason.message].filter(Boolean).join(' '))
      }
      if (results[3].status === 'fulfilled') setPricingRecords(results[3].value.pricing)
      else setPricingError(results[3].reason.message)
      if (results[4].status === 'fulfilled') setWeatherRecords(results[4].value.weather)
      else setWeatherError(results[4].reason.message)
      if (results[5].status === 'fulfilled') setFeedbackRecords(results[5].value.feedback)
      else setFeedbackError(results[5].reason.message)
    })
    return () => { active = false }
  }, [])

  const filteredQuotes = useMemo(() => quotes.filter((quote) => {
    const matchesText = `${quote.id} ${quote.company} ${quote.customerEmail} ${quote.route} ${quote.cargo} ${quote.dayOfWeek}`.toLowerCase().includes(query.toLowerCase())
    const matchesStatus = statusFilter === 'All statuses' || quote.status === statusFilter
    const matchesCustomer = customerFilter === 'All customers' || quote.customerEmail === customerFilter || quote.company === customerFilter
    return matchesText && matchesStatus && matchesCustomer
  }), [quotes, query, statusFilter, customerFilter])

  const filteredUsers = useMemo(() => {
    if (!userSearchQuery.trim()) return usersList
    const q = userSearchQuery.toLowerCase()
    return usersList.filter((u) =>
      u.email.toLowerCase().includes(q) ||
      (u.full_name && u.full_name.toLowerCase().includes(q)) ||
      (u.organization && u.organization.toLowerCase().includes(q)) ||
      (u.designation && u.designation.toLowerCase().includes(q)) ||
      u.role.toLowerCase().includes(q)
    )
  }, [usersList, userSearchQuery])
  const filteredRoutes = useMemo(() => {
    const search = routeSearchQuery.trim().toLowerCase()
    if (!search) return routes
    return routes.filter((route) => [
      route.route_id,
      route.origin,
      route.destination,
      route.route_type,
      route.carrier,
    ].some((value) => String(value || '').toLowerCase().includes(search)))
  }, [routes, routeSearchQuery])
  const filteredPricingRecords = useMemo(() => {
    const search = pricingSearchQuery.trim().toLowerCase()
    if (!search) return pricingRecords
    return pricingRecords.filter((record) => {
      const route = routes.find((item) => item.route_id === record.route_id)
      return [
        record.pricing_id,
        record.route_id,
        route?.origin,
        route?.destination,
        record.fuel_surcharge_usd,
        record.port_charge_usd,
        record.demand_factor,
        record.risk_surcharge_usd,
        record.target_margin_percent,
      ].some((value) => String(value ?? '').toLowerCase().includes(search))
    })
  }, [pricingRecords, routes, pricingSearchQuery])
  const filteredWeatherRecords = useMemo(() => {
    const search = weatherSearchQuery.trim().toLowerCase()
    if (!search) return weatherRecords
    return weatherRecords.filter((record) => {
      const route = routes.find((item) => item.route_id === record.route_id)
      return [
        record.weather_id,
        record.route_id,
        record.region,
        record.weather_condition,
        record.weather_risk,
        route?.origin,
        route?.destination,
      ].some((value) => String(value ?? '').toLowerCase().includes(search))
    })
  }, [weatherRecords, routes, weatherSearchQuery])
  const customerAccounts = useMemo(
    () => usersList.filter(isAccountActive),
    [usersList],
  )

  const routeLanes = useMemo(() => {
    const fastestByLane = new Map()
    routes.forEach((route) => {
      const laneKey = `${route.origin}-${route.destination}`
      const current = fastestByLane.get(laneKey)
      if (!current || route.transit_days < current.transit_days) {
        fastestByLane.set(laneKey, route)
      }
    })
    return Array.from(fastestByLane.values()).slice(0, 3)
  }, [routes])
  const routePortCount = useMemo(
    () => new Set(routes.flatMap((route) => [
      route.origin,
      route.destination,
    ].map((location) => String(location || '').trim().toLowerCase()).filter(Boolean))).size,
    [routes],
  )
  const routesWithoutPricing = useMemo(
    () => routes.filter((route) => !pricingRecords.some((record) => record.route_id === route.route_id)),
    [routes, pricingRecords],
  )
  const routesWithoutWeather = useMemo(
    () => routes.filter((route) => !weatherRecords.some((record) => record.route_id === route.route_id)),
    [routes, weatherRecords],
  )
  const directRouteCount = useMemo(
    () => routes.filter((route) => route.transshipments === 0).length,
    [routes],
  )
  const indirectRouteCount = useMemo(
    () => routes.filter((route) => route.transshipments > 0).length,
    [routes],
  )
  const approvedProfitQuotes = useMemo(
    () => quotes.filter(
      (quote) => quote.status === 'Approved' && Number.isFinite(quote.totalProfit),
    ),
    [quotes],
  )
  const approvedProfitRangeData = useMemo(() => {
    const today = new Date(currentDateTime)
    today.setHours(0, 0, 0, 0)
    const parseDate = (value) => {
      if (!value) return null
      const [year, month, day] = value.split('-').map(Number)
      const date = new Date(year, month - 1, day)
      return date.getFullYear() === year && date.getMonth() === month - 1 && date.getDate() === day
        ? date
        : null
    }

    let startDate
    let endDate = new Date(today)
    endDate.setHours(23, 59, 59, 999)
    if (profitRange === '7d') {
      startDate = new Date(today)
      startDate.setDate(startDate.getDate() - 6)
    } else if (profitRange === '12m') {
      startDate = new Date(today.getFullYear(), today.getMonth() - 11, 1)
    } else {
      startDate = parseDate(profitRangeStart)
      endDate = parseDate(profitRangeEnd)
      if (!startDate || !endDate) return { quotes: [], buckets: [] }
      startDate.setHours(0, 0, 0, 0)
      endDate.setHours(23, 59, 59, 999)
    }
    const endDay = new Date(endDate.getFullYear(), endDate.getMonth(), endDate.getDate())
    if (startDate > endDate || endDay > today) {
      return { quotes: [], buckets: [] }
    }

    const dateKey = (date) => `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, '0')}-${String(date.getDate()).padStart(2, '0')}`
    const monthKey = (date) => `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, '0')}`
    const inRangeQuotes = approvedProfitQuotes.filter((quote) => {
      if (!quote.approvedAt) return false
      const approvedAt = new Date(`${quote.approvedAt.replace(' ', 'T')}Z`)
      return !Number.isNaN(approvedAt.getTime()) && approvedAt >= startDate && approvedAt <= endDate
    })
    const dayCount = Math.floor(
      (Date.UTC(endDate.getFullYear(), endDate.getMonth(), endDate.getDate())
        - Date.UTC(startDate.getFullYear(), startDate.getMonth(), startDate.getDate()))
        / 86400000,
    ) + 1
    const useDailyBuckets = profitRange === '7d' || (profitRange === 'custom' && dayCount <= 31)
    const buckets = []

    if (useDailyBuckets) {
      const firstDay = new Date(startDate)
      firstDay.setHours(0, 0, 0, 0)
      const finalDay = new Date(endDate)
      finalDay.setHours(0, 0, 0, 0)
      for (const date = new Date(firstDay); date <= finalDay; date.setDate(date.getDate() + 1)) {
        buckets.push({
          key: dateKey(date),
          label: dayCount <= 7
            ? date.toLocaleDateString(undefined, { weekday: 'short' })
            : date.toLocaleDateString(undefined, { month: 'short', day: 'numeric' }),
          profit: 0,
        })
      }
    } else {
      const month = new Date(startDate.getFullYear(), startDate.getMonth(), 1)
      const finalMonth = new Date(endDate.getFullYear(), endDate.getMonth(), 1)
      for (; month <= finalMonth; month.setMonth(month.getMonth() + 1)) {
        buckets.push({
          key: monthKey(month),
          label: month.toLocaleDateString(undefined, { month: 'short', year: '2-digit' }),
          profit: 0,
        })
      }
    }
    const bucketByKey = new Map(buckets.map((bucket) => [bucket.key, bucket]))
    inRangeQuotes.forEach((quote) => {
      const approvedAt = new Date(`${quote.approvedAt.replace(' ', 'T')}Z`)
      const bucket = bucketByKey.get(useDailyBuckets ? dateKey(approvedAt) : monthKey(approvedAt))
      if (bucket) bucket.profit += quote.totalProfit
    })
    return { quotes: inRangeQuotes, buckets }
  }, [approvedProfitQuotes, currentDateTime, profitRange, profitRangeEnd, profitRangeStart])
  const approvedQuotationProfit = approvedProfitRangeData.quotes.reduce(
    (total, quote) => total + quote.totalProfit,
    0,
  )
  const approvedProfitRangeLabel = profitRange === '7d'
    ? 'Last 7 days'
    : profitRange === '12m'
      ? 'Last 12 months'
      : `${profitRangeStart || 'Start'} to ${profitRangeEnd || 'End'}`
  const approvedProfitByMonth = approvedProfitRangeData.buckets
  const mostRequestedRoutes = useMemo(() => {
    const counts = new Map()
    quotes.forEach((quote) => {
      const routeName = quote.route || 'Unknown route'
      const current = counts.get(routeName) || { route: routeName, count: 0 }
      current.count += 1
      counts.set(routeName, current)
    })
    return [...counts.values()]
      .sort((left, right) => right.count - left.count || left.route.localeCompare(right.route))
      .slice(0, 5)
  }, [quotes])
  const maxApprovedProfit = Math.max(0, ...approvedProfitByMonth.map((month) => month.profit))
  const maxRequestedRouteCount = Math.max(1, ...mostRequestedRoutes.map((route) => route.count))
  const approvedProfitMonthTotal = approvedProfitByMonth.reduce(
    (total, month) => total + month.profit,
    0,
  )
  const quoteStatusData = useMemo(() => {
    const counts = new Map(QUOTATION_STATUS_ORDER.map((status) => [status, 0]))
    quotes
      .filter((quote) => !HIDDEN_DASHBOARD_STATUSES.has(quote.status))
      .forEach((quote) => {
        counts.set(quote.status, (counts.get(quote.status) || 0) + 1)
      })
    return [...counts].map(([status, count]) => ({
      status,
      color: QUOTATION_STATUS_COLORS[status] || '#8b9aa2',
      count,
    }))
  }, [quotes])
  const quoteTrendData = useMemo(() => {
    const countsByDate = new Map()
    quotes.forEach((quote) => {
      if (!quote.createdAt) return
      const createdAt = new Date(`${quote.createdAt.replace(' ', 'T')}Z`)
      if (Number.isNaN(createdAt.getTime())) return
      const key = dateKey(createdAt)
      countsByDate.set(key, (countsByDate.get(key) || 0) + 1)
    })

    const today = new Date(currentDateTime)
    today.setHours(0, 0, 0, 0)
    const parseDateInput = (value) => {
      if (!value) return null
      const [year, month, day] = value.split('-').map(Number)
      const date = new Date(year, month - 1, day)
      return date.getFullYear() === year && date.getMonth() === month - 1 && date.getDate() === day
        ? date
        : null
    }

    let startDate
    let endDate = today
    if (quoteTrendRange === '7d' || quoteTrendRange === '30d') {
      startDate = new Date(today)
      startDate.setDate(today.getDate() - (quoteTrendRange === '7d' ? 6 : 29))
    } else if (quoteTrendRange === '12m') {
      startDate = new Date(today.getFullYear(), today.getMonth() - 11, 1)
    } else {
      startDate = parseDateInput(quoteTrendStart)
      endDate = parseDateInput(quoteTrendEnd)
      if (!startDate || !endDate) return []
      startDate.setHours(0, 0, 0, 0)
      endDate.setHours(0, 0, 0, 0)
    }
    if (startDate > endDate || endDate > today) return []

    const calendarDay = (date) => Date.UTC(date.getFullYear(), date.getMonth(), date.getDate()) / 86400000
    const dayCount = calendarDay(endDate) - calendarDay(startDate) + 1
    const bucketUnit = dayCount <= 14 ? 'day' : dayCount <= 90 ? 'week' : 'month'
    const countBetween = (firstDay, lastDay) => {
      let count = 0
      const date = new Date(firstDay)
      while (date <= lastDay) {
        count += countsByDate.get(dateKey(date)) || 0
        date.setDate(date.getDate() + 1)
      }
      return count
    }
    const makeBucket = (firstDay, lastDay, label) => ({
      key: dateKey(firstDay),
      label,
      count: countBetween(firstDay, lastDay),
    })

    if (bucketUnit === 'day') {
      return Array.from({ length: dayCount }, (_, index) => {
        const date = new Date(startDate)
        date.setDate(startDate.getDate() + index)
        const label = dayCount <= 7
          ? date.toLocaleDateString(undefined, { weekday: 'short' })
          : date.toLocaleDateString(undefined, { month: 'short', day: 'numeric' })
        return makeBucket(date, date, label)
      })
    }

    if (bucketUnit === 'week') {
      const buckets = []
      const weekStart = new Date(startDate)
      while (weekStart <= endDate) {
        const weekEnd = new Date(weekStart)
        weekEnd.setDate(weekEnd.getDate() + 6)
        if (weekEnd > endDate) weekEnd.setTime(endDate.getTime())
        buckets.push(makeBucket(
          weekStart,
          weekEnd,
          weekStart.toLocaleDateString(undefined, { month: 'short', day: 'numeric' }),
        ))
        weekStart.setDate(weekStart.getDate() + 7)
      }
      return buckets
    }

    const buckets = []
    const monthStart = new Date(startDate.getFullYear(), startDate.getMonth(), 1)
    while (monthStart <= endDate) {
      const monthEnd = new Date(monthStart.getFullYear(), monthStart.getMonth() + 1, 0)
      const bucketStart = monthStart < startDate ? startDate : monthStart
      const bucketEnd = monthEnd > endDate ? endDate : monthEnd
      buckets.push(makeBucket(
        bucketStart,
        bucketEnd,
        monthStart.toLocaleDateString(undefined, { month: 'short', year: '2-digit' }),
      ))
      monthStart.setMonth(monthStart.getMonth() + 1)
    }
    return buckets
  }, [quotes, currentDateTime, quoteTrendRange, quoteTrendStart, quoteTrendEnd])
  const quoteTrendTotal = quoteTrendData.reduce((total, bucket) => total + bucket.count, 0)
  const quoteTrendDescription = quoteTrendRange === '7d'
    ? 'New requests over the last 7 days'
    : quoteTrendRange === '30d'
      ? 'New requests over the last 30 days'
      : quoteTrendRange === '12m'
        ? 'New requests over the last 12 months'
        : 'New requests in the selected date range'
  const maxQuoteTrendCount = Math.max(1, ...quoteTrendData.map((day) => day.count))
  const quoteStatusTotal = quoteStatusData.reduce((total, item) => total + item.count, 0)

  async function addQuote(form) {
    const result = await apiRequest('/api/quotations', {
      method: 'POST',
      body: JSON.stringify({
        customer_user_id: Number(form.customer_user_id),
        route_id: form.route_id,
        cargo_type: form.cargo_type,
        cargo_source: form.cargo_source,
        cargo_verification_id: form.cargo_verification_id
          ? Number(form.cargo_verification_id)
          : null,
        hs_code: form.hs_code.trim() || null,
        containers: Number(form.containers),
      }),
    })
    const newQuote = quoteFromApi(result)
    setQuotes((current) => [newQuote, ...current])
    setCreatedQuoteForPdf(newQuote)
    setShowQuoteForm(false)
    loadUsers()
    setDataError('')
    try {
      await uploadSupportingDocuments(result.id, form.supportingFiles)
    } catch (uploadError) {
      setDataError(
        `Quotation ${newQuote.id} was created, but a supporting document could not be uploaded. The customer can upload the missing file from their quotation details. ${uploadError.message}`,
      )
    }
  }

  async function updateQuoteStatus(quoteRawId, newStatus, adminComment) {
    const result = await apiRequest(`/api/admin/quotations/${quoteRawId}/status`, {
      method: 'PATCH',
      body: JSON.stringify({ status: newStatus, admin_comment: adminComment }),
    })
    const updated = quoteFromApi(result.quotation)
    updated.priceChanged = result.price_changed
    setQuotes((current) => current.map((q) => (q.rawId === quoteRawId ? updated : q)))
    setSelectedQuote(updated)
    return updated
  }

  async function updateQuoteCustomsStatus(quoteRawId, customsStatus, comment) {
    const result = await apiRequest(
      `/api/admin/quotations/${quoteRawId}/customs-status`,
      {
        method: 'PATCH',
        body: JSON.stringify({ status: customsStatus, comment }),
      },
    )
    const updated = quoteFromApi(result.quotation)
    updated.customsAssessment = result.customs_assessment
    setQuotes((current) => current.map((quote) => (
      quote.rawId === quoteRawId ? updated : quote
    )))
    setSelectedQuote(updated)
    return updated
  }

  async function updateShipmentStatus(quoteRawId, newStatus) {
    const result = await apiRequest(`/api/admin/quotations/${quoteRawId}/shipment-status`, {
      method: 'PATCH',
      body: JSON.stringify({ status: newStatus }),
    })
    const updated = quoteFromApi(result.quotation)
    setQuotes((current) => current.map((quote) => (
      quote.rawId === quoteRawId ? updated : quote
    )))
    setSelectedShipmentQuote(null)
  }

  async function createCustomerAccount(account) {
    const result = await apiRequest('/api/admin/users', {
      method: 'POST',
      body: JSON.stringify(account),
    })
    setAccountNotice(`Account created for ${result.user.full_name} (${result.user.email}).`)
    setShowAccountForm(false)
    loadUsers()
  }

  function startRouteEdit(route) {
    setEditingRouteId(route.route_id)
    setRouteForm({
      route_id: route.route_id,
      origin: route.origin,
      destination: route.destination,
      distance_nm: String(route.distance_nm),
      transit_days: String(route.transit_days),
      transshipments: String(route.transshipments),
      route_type: route.route_type,
      base_freight_usd: String(route.base_freight_usd),
    })
    setRouteError('')
    setRouteNotice('')
  }

  async function saveRoute(event) {
    event.preventDefault()
    if (!routeForm) return
    setIsSavingRoute(true)
    setRouteError('')
    setRouteNotice('')
    const payload = {
      ...routeForm,
      distance_nm: Number(routeForm.distance_nm),
      transit_days: Number(routeForm.transit_days),
      transshipments: Number(routeForm.transshipments),
      base_freight_usd: Number(routeForm.base_freight_usd),
    }
    try {
      const result = await apiRequest(
        editingRouteId ? `/api/admin/routes/${encodeURIComponent(editingRouteId)}` : '/api/admin/routes',
        {
          method: editingRouteId ? 'PUT' : 'POST',
          body: JSON.stringify(payload),
        },
      )
      setRoutes((current) => editingRouteId
        ? current.map((route) => route.route_id === editingRouteId ? result.route : route)
        : [...current, result.route])
      setRouteNotice(`Route ${result.route.route_id} ${editingRouteId ? 'updated' : 'added'}.`)
      setRouteForm(null)
      setEditingRouteId('')
    } catch (error) {
      setRouteError(error.message)
    } finally {
      setIsSavingRoute(false)
    }
  }

  async function removeRoute(route) {
    if (!window.confirm(`Delete route ${route.route_id} (${route.origin} → ${route.destination})?`)) return
    setRouteError('')
    setRouteNotice('')
    try {
      await apiRequest(`/api/admin/routes/${encodeURIComponent(route.route_id)}`, { method: 'DELETE' })
      setRoutes((current) => current.filter((item) => item.route_id !== route.route_id))
      if (editingRouteId === route.route_id) {
        setRouteForm(null)
        setEditingRouteId('')
      }
      setRouteNotice(`Route ${route.route_id} deleted.`)
    } catch (error) {
      setRouteError(error.message)
    }
  }

  function startPricingEdit(record) {
    setEditingPricingId(record.pricing_id)
    setPricingForm({
      pricing_id: record.pricing_id,
      route_id: record.route_id,
      fuel_surcharge_usd: String(record.fuel_surcharge_usd),
      port_charge_usd: String(record.port_charge_usd),
      demand_factor: String(record.demand_factor),
      risk_surcharge_usd: String(record.risk_surcharge_usd),
      target_margin_percent: String(record.target_margin_percent),
    })
    setPricingError('')
    setPricingNotice('')
  }

  async function refreshRoutesAfterPricingChange() {
    try {
      const result = await apiRequest('/api/routes')
      setRoutes(result.routes)
    } catch (error) {
      setRouteError(`Pricing was saved, but route prices could not be refreshed: ${error.message}`)
    }
  }

  async function savePricing(event) {
    event.preventDefault()
    if (!pricingForm) return
    const isEditing = Boolean(editingPricingId)
    setIsSavingPricing(true)
    setPricingError('')
    setPricingNotice('')
    const payload = {
      route_id: pricingForm.route_id,
      fuel_surcharge_usd: Number(pricingForm.fuel_surcharge_usd),
      port_charge_usd: Number(pricingForm.port_charge_usd),
      demand_factor: Number(pricingForm.demand_factor),
      risk_surcharge_usd: Number(pricingForm.risk_surcharge_usd),
      target_margin_percent: Number(pricingForm.target_margin_percent),
    }
    if (!isEditing) payload.pricing_id = pricingForm.pricing_id
    try {
      const result = await apiRequest(
        isEditing
          ? `/api/admin/pricing/${encodeURIComponent(editingPricingId)}`
          : '/api/admin/pricing',
        {
          method: isEditing ? 'PUT' : 'POST',
          body: JSON.stringify(payload),
        },
      )
      setPricingRecords((current) => isEditing
        ? current.map((record) => record.pricing_id === editingPricingId ? result.pricing : record)
        : [...current, result.pricing])
      setPricingNotice(`Pricing ${result.pricing.pricing_id} ${isEditing ? 'updated' : 'added'}.`)
      setPricingForm(null)
      setEditingPricingId('')
      await refreshRoutesAfterPricingChange()
    } catch (error) {
      setPricingError(error.message)
    } finally {
      setIsSavingPricing(false)
    }
  }

  async function removePricing(record) {
    const route = routes.find((item) => item.route_id === record.route_id)
    const routeLabel = route ? `${route.origin} → ${route.destination}` : record.route_id
    if (!window.confirm(`Delete pricing ${record.pricing_id} for ${routeLabel}? New quotations for this route will be unavailable until pricing is added again.`)) return
    setPricingError('')
    setPricingNotice('')
    try {
      await apiRequest(`/api/admin/pricing/${encodeURIComponent(record.pricing_id)}`, { method: 'DELETE' })
      setPricingRecords((current) => current.filter((item) => item.pricing_id !== record.pricing_id))
      if (editingPricingId === record.pricing_id) {
        setPricingForm(null)
        setEditingPricingId('')
      }
      setPricingNotice(`Pricing ${record.pricing_id} deleted.`)
      await refreshRoutesAfterPricingChange()
    } catch (error) {
      setPricingError(error.message)
    }
  }

  function startWeatherEdit(record) {
    setEditingWeatherId(record.weather_id)
    setWeatherForm({
      weather_id: record.weather_id,
      route_id: record.route_id,
      region: record.region,
      wind_speed_knots: String(record.wind_speed_knots),
      wave_height_m: String(record.wave_height_m),
      visibility_km: String(record.visibility_km),
      storm_probability: String(record.storm_probability),
      weather_condition: record.weather_condition,
    })
    setWeatherError('')
    setWeatherNotice('')
  }

  async function saveWeather(event) {
    event.preventDefault()
    if (!weatherForm) return
    const isEditing = Boolean(editingWeatherId)
    setIsSavingWeather(true)
    setWeatherError('')
    setWeatherNotice('')
    const payload = {
      route_id: weatherForm.route_id,
      region: weatherForm.region,
      wind_speed_knots: Number(weatherForm.wind_speed_knots),
      wave_height_m: Number(weatherForm.wave_height_m),
      visibility_km: Number(weatherForm.visibility_km),
      storm_probability: Number(weatherForm.storm_probability),
      weather_condition: weatherForm.weather_condition,
    }
    if (!isEditing) payload.weather_id = weatherForm.weather_id
    try {
      const result = await apiRequest(
        isEditing
          ? `/api/admin/weather/${encodeURIComponent(editingWeatherId)}`
          : '/api/admin/weather',
        {
          method: isEditing ? 'PUT' : 'POST',
          body: JSON.stringify(payload),
        },
      )
      setWeatherRecords((current) => isEditing
        ? current.map((record) => record.weather_id === editingWeatherId ? result.weather : record)
        : [...current, result.weather])
      setWeatherNotice(`Weather ${result.weather.weather_id} ${isEditing ? 'updated' : 'added'}.`)
      setWeatherForm(null)
      setEditingWeatherId('')
      await refreshData()
    } catch (error) {
      setWeatherError(error.message)
    } finally {
      setIsSavingWeather(false)
    }
  }

  async function removeWeather(record) {
    const route = routes.find((item) => item.route_id === record.route_id)
    const routeLabel = route ? `${route.origin} → ${route.destination}` : record.route_id
    if (!window.confirm(`Delete weather record ${record.weather_id} for ${routeLabel}?`)) return
    setWeatherError('')
    setWeatherNotice('')
    try {
      await apiRequest(`/api/admin/weather/${encodeURIComponent(record.weather_id)}`, { method: 'DELETE' })
      setWeatherRecords((current) => current.filter((item) => item.weather_id !== record.weather_id))
      if (editingWeatherId === record.weather_id) {
        setWeatherForm(null)
        setEditingWeatherId('')
      }
      setWeatherNotice(`Weather ${record.weather_id} deleted.`)
      await refreshData()
    } catch (error) {
      setWeatherError(error.message)
    }
  }

  async function handleDeleteUser(userId, userEmail) {
    if (!window.confirm(`Are you sure you want to delete user account "${userEmail}"? All associated quotations will be permanently removed.`)) {
      return
    }
    try {
      await apiRequest(`/api/admin/users/${userId}`, { method: 'DELETE' })
      setAccountNotice(`User ${userEmail} was removed.`)
      await loadUsers()
      // Refresh quotations as well
      const quotesRes = await apiRequest('/api/admin/quotations')
      setQuotes(quotesRes.quotations.map(quoteFromApi))
    } catch (err) {
      setQuoteError(err.message)
    }
  }

  function filterQuotesByCustomer(email) {
    setCustomerFilter(email)
    setActiveNav('Quotations')
  }

  const navItems = [
    { label: 'Dashboard', icon: 'grid' },
    { label: 'Quotations', icon: 'file', count: quotes.length },
    { label: 'Customer Details', icon: 'users', count: customerCount },
    { label: 'Supporting Documents', icon: 'file' },
    { label: 'Cargo Verification', icon: 'file' },
    { label: 'Routes', icon: 'ship' },
    { label: 'Pricing Management', icon: 'settings' },
    { label: 'Weather Management', icon: 'cloud' },
    { label: 'Stakeholder Feedback', icon: 'mail', count: feedbackRecords.length },
    { label: 'My profile', icon: 'settings' },
  ]

  const displayName = user.full_name || user.email.split('@')[0].replace(/[._-]/g, ' ').replace(/\b\w/g, (letter) => letter.toUpperCase()) || 'Admin'

  function navigateTo(item) {
    setActiveNav(item.label)
    if (item.label === 'Stakeholder Feedback') loadFeedbackRecords()
  }

  function returnToDashboard() {
    setActiveNav('Dashboard')
    setShowQuoteForm(false)
    setShowAccountForm(false)
    setSelectedQuote(null)
    setSelectedShipmentQuote(null)
    setTrackingQuote(null)
    window.scrollTo({ top: 0, behavior: 'smooth' })
  }

  async function signOut() {
    setIsLoggingOut(true)
    setLogoutError('')
    try {
      await onLogout()
    } catch (error) {
      setLogoutError(error.message)
    } finally {
      setIsLoggingOut(false)
    }
  }

  return (
    <main className="admin-shell">
      <aside className="sidebar">
        <div className="sidebar-brand"><Brand inverse /></div>
        <div className="workspace-switcher">
          <div className="workspace-icon">A</div>
          <div className="workspace-details"><strong>AMFO Logistics</strong><span>Freight operations</span></div>
          <span className="switcher-caret">⌄</span>
        </div>
        <div className="nav-label">WORKSPACE</div>
        <nav className="side-nav" aria-label="Main navigation">
          {navItems.map((item) => (
            <button className={`nav-item${activeNav === item.label ? ' active' : ''}`} key={item.label} onClick={() => navigateTo(item)} type="button">
              <Icon name={item.icon} size={18} /><span>{item.label}</span>{item.count && <span className="nav-count">{item.count}</span>}
            </button>
          ))}
        </nav>
        <div className="sidebar-bottom">
          <div className="support-card"><span className="support-light" /><strong>Operations workspace</strong><span>Refresh to load the latest data</span></div>
          <button className="sidebar-user" onClick={signOut} type="button" aria-label="Sign out" disabled={isLoggingOut}>
            <span className="avatar">AM</span><span className="user-copy"><strong>{displayName}</strong><small>Administrator</small></span><span className="logout-icon">Sign out</span>
          </button>
        </div>
      </aside>

      <div className="admin-main">
        <header className="topbar">
          <div className="breadcrumbs"><span>Workspace</span><Icon name="chevron" size={14} /><strong>{activeNav}</strong></div>
          <div className="topbar-actions">
            <span className="topbar-date"><span>{currentDay}, {currentDate}</span></span>
            <button className="secondary-button refresh-button" type="button" onClick={refreshData} disabled={isRefreshing}>
              <Icon name="refresh" size={15} /> {isRefreshing ? 'Refreshing…' : 'Refresh'}
            </button>
            <NotificationBell />
            <button className="exit-button" type="button" onClick={returnToDashboard} aria-label="Return to admin dashboard" title="Return to admin dashboard">
              <Icon name="grid" size={16} /><span>Exit</span>
            </button>
            <button className="exit-button signout-button mobile-signout" type="button" aria-label="Sign out" title="Sign out" onClick={signOut} disabled={isLoggingOut}>
              <Icon name="logout" size={16} /><span>{isLoggingOut ? 'Signing out' : 'Sign out'}</span>
            </button>
            <span className="top-avatar">AM</span>
          </div>
        </header>
        <div className="dashboard-content">
          {logoutError && <p className="logout-error" role="alert">{logoutError}</p>}
          {authNotice && <p className="account-notice" role="status">{authNotice}</p>}
          {accountNotice && <p className="account-notice" role="status">{accountNotice}</p>}
          {createdQuoteForPdf && <div className="quote-created-notice" role="status">
            <span className="quote-created-confirmation"><Icon name="check" size={16} />Quotation {createdQuoteForPdf.id} created successfully.</span>
            <button type="button" className="download-pdf-button" onClick={() => downloadQuotationPdf(createdQuoteForPdf, routes.find((route) => route.route_id === createdQuoteForPdf.routeId))}>
              <Icon name="download" size={14} /> Download PDF
            </button>
            <button type="button" className="dismiss-notice" onClick={() => setCreatedQuoteForPdf(null)}>Dismiss</button>
          </div>}
          {activeNav === 'Dashboard' && <>
          <section className="welcome-row" id="overview">
            <div><div className="section-eyebrow">{currentDay.toUpperCase()}, {currentDate.toUpperCase()} <span className="tiny-sun">✳</span> {greetingKicker}</div><h1>{welcome.greeting}, {displayName.split(' ')[0]} <span className="wave">✦</span></h1><p>{welcome.message}</p></div>
            <div className="welcome-actions">
              <button className="secondary-button" type="button" onClick={() => { setAccountNotice(''); setShowAccountForm(true) }}><Icon name="users" size={16} /> Create account</button>
              <button className="primary-button" type="button" onClick={() => setShowQuoteForm(true)}><Icon name="plus" size={17} /> New quotation</button>
            </div>
          </section>

          <section className="metrics-grid" aria-label="Business overview">
            <article className="metric-card"><div className="metric-heading"><span>Total quotations</span><span className="metric-icon blue"><Icon name="file" size={17} /></span></div><div className="metric-number">{String(quotes.length).padStart(3, '0')}</div><div className="metric-foot"><span className="metric-neutral">Persistent requests</span></div><div className="metric-spark spark-blue"><i /><i /><i /><i /><i /><i /><i /><i /><i /><i /><i /><i /></div></article>
            <article className="metric-card"><div className="metric-heading"><span>Total routes</span><span className="metric-icon teal"><Icon name="ship" size={18} /></span></div><div className="metric-number">{routes.length}</div><div className="metric-foot"><span className="metric-neutral">{directRouteCount} direct · {indirectRouteCount} indirect</span></div><div className="metric-spark spark-teal"><i /><i /><i /><i /><i /><i /><i /><i /><i /><i /><i /><i /></div></article>
            <article className="metric-card"><div className="metric-heading"><span>Pending review</span><span className="metric-icon amber"><Icon name="clock" size={18} /></span></div><div className="metric-number">{quotes.filter((quote) => PENDING_REVIEW_STATUSES.has(quote.status)).length}</div><div className="metric-foot"><span className="metric-neutral">Awaiting verification</span></div><div className="metric-spark spark-amber"><i /><i /><i /><i /><i /><i /><i /><i /><i /><i /><i /><i /></div></article>
            <article className="metric-card"><div className="metric-heading"><span>Customer accounts</span><span className="metric-icon violet"><Icon name="users" size={18} /></span></div><div className="metric-number">{customerCount}</div><div className="metric-foot"><span className="metric-neutral">Registered customers</span></div><div className="metric-spark spark-violet"><i /><i /><i /><i /><i /><i /><i /><i /><i /><i /><i /><i /></div></article>
            <article className="metric-card"><div className="metric-heading"><span>Approved quote profit</span><span className="metric-icon teal"><Icon name="check" size={17} /></span></div><div className="metric-number profit-metric-number">{formatUsd(approvedQuotationProfit)}</div><div className="metric-foot"><span className="metric-neutral">Estimated profit · {approvedProfitRangeData.quotes.length} approved · {approvedProfitRangeLabel}</span></div><div className="metric-spark spark-teal"><i /><i /><i /><i /><i /><i /><i /><i /><i /><i /><i /><i /></div></article>
          </section>

          <section className="dashboard-charts-grid" aria-label="Quotation insights">
            <article className="panel chart-panel">
              <div className="chart-panel-heading">
                <div><h2>Quotation volume</h2><p>{quoteTrendDescription}</p></div>
                <div className="chart-period-controls">
                  <select
                    className="chart-period-select"
                    aria-label="Quotation volume date range"
                    value={quoteTrendRange}
                    onChange={(event) => setQuoteTrendRange(event.target.value)}
                  >
                    <option value="7d">Last 7 days</option>
                    <option value="30d">Last month (30 days)</option>
                    <option value="12m">Last year (12 months)</option>
                    <option value="custom">Custom range</option>
                  </select>
                  {quoteTrendRange === 'custom' && <div className="chart-custom-range">
                    <label>From
                      <input
                        type="date"
                        value={quoteTrendStart}
                        max={quoteTrendEnd || formatDateInput(currentDateTime)}
                        onChange={(event) => setQuoteTrendStart(event.target.value)}
                      />
                    </label>
                    <label>To
                      <input
                        type="date"
                        value={quoteTrendEnd}
                        min={quoteTrendStart || undefined}
                        max={formatDateInput(currentDateTime)}
                        onChange={(event) => setQuoteTrendEnd(event.target.value)}
                      />
                    </label>
                  </div>}
                  <span className="chart-period-label">{quoteTrendTotal} requests</span>
                </div>
              </div>
              {quoteTrendData.length
                ? <div className="quote-trend-chart-scroll">
                  <div
                    className="quote-trend-chart"
                    role="img"
                    aria-label={`Quotation volume: ${quoteTrendData.map((day) => `${day.label} ${day.count}`).join(', ')}`}
                    style={{
                      gridTemplateColumns: `repeat(${quoteTrendData.length}, minmax(0, 1fr))`,
                      minWidth: quoteTrendData.length > 14 ? `${quoteTrendData.length * 42}px` : undefined,
                    }}
                  >
                    {quoteTrendData.map((day) => (
                      <div className="quote-trend-column" key={day.key} title={`${day.label}: ${day.count} quotations`}>
                        <span className="quote-trend-value">{day.count}</span>
                        <div className="quote-trend-bar-track">
                          <span
                            className="quote-trend-bar"
                            style={{ height: day.count ? `${Math.max(8, (day.count / maxQuoteTrendCount) * 100)}%` : '0%' }}
                          />
                        </div>
                        <span className="quote-trend-day">{day.label}</span>
                      </div>
                    ))}
                  </div>
                </div>
                : <p className="quote-trend-empty">Choose a valid start and end date to view quotation volume.</p>}
            </article>

            <article className="panel chart-panel">
              <div className="chart-panel-heading">
                <div><h2>Quotation status</h2><p>Current request breakdown</p></div>
                <strong className="chart-total">{quoteStatusTotal}</strong>
              </div>
              <div
                className="quote-status-chart"
                role="img"
                aria-label={`Quotation status counts: ${quoteStatusData.map((item) => `${item.status} ${item.count}`).join(', ')}`}
              >
                {quoteStatusData.map((item) => (
                  <div className="quote-status-row" key={item.status}>
                    <span className="quote-status-label">{item.status}</span>
                    <span className="quote-status-track">
                      <span
                        className="quote-status-bar"
                        style={{
                          width: `${quoteStatusTotal ? (item.count / quoteStatusTotal) * 100 : 0}%`,
                          backgroundColor: item.color,
                        }}
                      />
                    </span>
                    <strong>{item.count}</strong>
                  </div>
                ))}
              </div>
            </article>
          </section>

          <section className="dashboard-insights-grid" aria-label="Profit and most requested routes">
            <article className="panel chart-panel">
              <div className="chart-panel-heading">
                <div><h2>Approved quotation profit</h2><p>Estimated profit by approval date · {approvedProfitRangeLabel}</p></div>
                <div className="chart-period-controls">
                  <select
                    className="chart-period-select"
                    aria-label="Approved quotation profit date range"
                    value={profitRange}
                    onChange={(event) => setProfitRange(event.target.value)}
                  >
                    <option value="7d">Last 7 days</option>
                    <option value="12m">Last year (12 months)</option>
                    <option value="custom">Custom range</option>
                  </select>
                  {profitRange === 'custom' && <div className="chart-custom-range">
                    <label>From
                      <input
                        type="date"
                        value={profitRangeStart}
                        max={profitRangeEnd || formatDateInput(currentDateTime)}
                        onChange={(event) => setProfitRangeStart(event.target.value)}
                      />
                    </label>
                    <label>To
                      <input
                        type="date"
                        value={profitRangeEnd}
                        min={profitRangeStart || undefined}
                        max={formatDateInput(currentDateTime)}
                        onChange={(event) => setProfitRangeEnd(event.target.value)}
                      />
                    </label>
                  </div>}
                  <strong className="chart-total">{formatUsd(approvedProfitMonthTotal)}</strong>
                </div>
              </div>
              {approvedProfitRangeData.quotes.length
                ? <div className="quote-trend-chart-scroll">
                  <div
                    className="profit-trend-chart"
                    role="img"
                    aria-label={`Approved quotation profit by period: ${approvedProfitByMonth.map((month) => `${month.label} ${formatUsd(month.profit)}`).join(', ')}`}
                    style={{
                      gridTemplateColumns: `repeat(${approvedProfitByMonth.length}, minmax(0, 1fr))`,
                      minWidth: approvedProfitByMonth.length > 14 ? `${approvedProfitByMonth.length * 42}px` : undefined,
                    }}
                  >
                  {approvedProfitByMonth.map((month) => (
                    <div className="profit-trend-column" key={month.key} title={`${month.label}: ${formatUsd(month.profit)}`}>
                      <span className="profit-trend-value">{new Intl.NumberFormat(undefined, { notation: 'compact', maximumFractionDigits: 1 }).format(month.profit)}</span>
                      <div className="profit-trend-bar-track">
                        <span
                          className="profit-trend-bar"
                          style={{ height: month.profit > 0 && maxApprovedProfit > 0 ? `${Math.max(8, (month.profit / maxApprovedProfit) * 100)}%` : '0%' }}
                        />
                      </div>
                      <span className="quote-trend-day">{month.label}</span>
                    </div>
                  ))}
                  </div>
                </div>
                : <p className="quote-trend-empty">{profitRange === 'custom' && (profitRangeStart > profitRangeEnd || profitRangeEnd > formatDateInput(currentDateTime)) ? 'Choose a valid date range up to today.' : 'No approved quotation profit in this date range.'}</p>}
            </article>

            <article className="panel chart-panel">
              <div className="chart-panel-heading">
                <div><h2>Most requested routes</h2><p>Routes with the most quotation requests</p></div>
                <strong className="chart-total">{quotes.length} requests</strong>
              </div>
              {mostRequestedRoutes.length
                ? <div className="top-routes-chart" role="img" aria-label={`Most requested routes: ${mostRequestedRoutes.map((item) => `${item.route}, ${item.count} requests`).join('; ')}`}>
                  {mostRequestedRoutes.map((item) => (
                    <div className="top-route-row" key={item.route} title={`${item.route}: ${item.count} quotation requests`}>
                      <div className="top-route-label">
                        <span>{item.route}</span>
                        <strong>{item.count}</strong>
                      </div>
                      <span className="top-route-track">
                        <span style={{ width: `${(item.count / maxRequestedRouteCount) * 100}%` }} />
                      </span>
                    </div>
                  ))}
                </div>
                : <p className="quote-trend-empty">Requested routes will appear here when quotations are submitted.</p>}
            </article>
          </section>

          <section className="dashboard-overview-grid" aria-label="Recent activity and route highlights">
            <article className="panel overview-panel">
              <div className="overview-panel-heading">
                <div><h2>Recent quotations</h2><p>Latest customer requests</p></div>
                <button className="view-all" type="button" onClick={() => setActiveNav('Quotations')}>View all <Icon name="arrow" size={15} /></button>
              </div>
              {quotes.length
                ? <div className="overview-quote-list">
                  {quotes.slice(0, 4).map((quote) => (
                    <div className="overview-quote-row" key={quote.rawId}>
                      <span className="overview-quote-id">{quote.id}</span>
                      <span className="overview-quote-copy"><strong>{quote.company}</strong><small>{quote.route}</small></span>
                      <span className={`status-pill status-${quote.status.toLowerCase().replace(/\s+/g, '-')}`}><i />{quote.status}</span>
                    </div>
                  ))}
                </div>
                : <p className="overview-empty">Customer quotations will appear here when submitted.</p>}
            </article>

            <article className="panel overview-panel">
              <div className="overview-panel-heading">
                <div><h2>Route highlights</h2><p>Fastest options across the route catalog</p></div>
                <button className="view-all" type="button" onClick={() => setActiveNav('Routes')}>All routes <Icon name="arrow" size={15} /></button>
              </div>
              <div className="overview-route-list">
                {routeLanes.map((route) => (
                  <div className="overview-route-row" key={route.route_id}>
                    <span className="route-symbol"><Icon name="ship" size={15} /></span>
                    <span><strong>{route.origin} <i>→</i> {route.destination}</strong><small>{route.distance_nm.toLocaleString()} nm · {route.transit_days} days</small></span>
                  </div>
                ))}
                {!routeLanes.length && <p className="overview-empty">Route highlights will appear when the catalog loads.</p>}
              </div>
            </article>
          </section>
          </>}

          {activeNav === 'Quotations' && <article className="panel quotes-panel admin-page-panel" id="quotations">
              <div className="panel-heading"><div><h2>Customer quotations</h2><p>Review requests, track routes and ETAs, and verify quotation statuses.</p></div><button className="view-all" type="button" onClick={() => { setStatusFilter('All statuses'); setCustomerFilter('All customers'); setQuery('') }}>Clear filters <Icon name="arrow" size={15} /></button></div>
              <div className="table-toolbar">
                <div className="search-field"><Icon name="search" size={17} /><input type="search" placeholder="Search quotations by ID, customer, route..." aria-label="Search quotations" value={query} onChange={(event) => setQuery(event.target.value)} /></div>
                <select aria-label="Filter by customer" value={customerFilter} onChange={(event) => setCustomerFilter(event.target.value)}>
                  <option value="All customers">All customers</option>
                  {usersList.map((u) => <option key={u.id} value={u.email}>{u.full_name ? `${u.full_name} (${u.email})` : u.email}</option>)}
                </select>
                <select aria-label="Filter by status" value={statusFilter} onChange={(event) => setStatusFilter(event.target.value)}>
                  <option>All statuses</option>
                  <option>Pending</option>
                  <option>Submitted</option>
                  <option>Changes Requested</option>
                  <option>Resubmitted</option>
                  <option>Approved</option>
                  <option>Rejected</option>
                </select>
              </div>
              {quoteError && <p className="quote-error" role="alert">{quoteError}</p>}
              <div className="table-scroll"><table><thead><tr><th>QUOTE ID</th><th>DATE</th><th>CUSTOMER</th><th>ROUTE & ETA</th><th>AMOUNT</th><th>TOTAL PROFIT</th><th>QUOTE STATUS</th><th>SHIPMENT STATUS</th><th>ACTIONS</th></tr></thead><tbody>
                {filteredQuotes.map((quote) => <tr key={quote.id}>
                  <td className="quote-id"><strong>{quote.id}</strong><small>{quote.dayOfWeek}</small></td>
                  <td className="date-cell"><span className="date-text">{quote.date}</span></td>
                  <td className="customer-cell"><span className="company-avatar">{quote.company.charAt(0)}</span><span>{quote.company}<small>{quote.customerEmail || quote.cargo}</small></span></td>
                  <td className="route-cell">
                    <span>{quote.route}</span>
                    <small className="ports-sub">ETA: {quote.etaDayOfWeek}, {quote.etaDate} ({quote.transitDays}d)</small>
                  </td>
                  <td className="amount-cell">{quote.amount}</td>
                  <td className="amount-cell">{quote.totalProfit == null ? '—' : formatUsd(quote.totalProfit)}</td>
                  <td><span className={`status-pill status-${quote.status.toLowerCase().replace(/\s+/g, '-')}`}><i />{quote.status}</span></td>
                  <td><span className="shipment-status-label">{quote.shipmentStatus}</span></td>
                  <td>
                    <div className="table-action-group">
                      <button className="verify-action-pill" type="button" onClick={() => downloadQuotationPdf(quote, routes.find((route) => route.route_id === quote.routeId))} title={`Download ${quote.id} as PDF`}>
                        <Icon name="download" size={12} /> PDF
                      </button>
                      <button className="verify-action-pill pill-track" type="button" onClick={() => setTrackingQuote(quote)}><Icon name="compass" size={12} /> Track</button>
                      <button className="verify-action-pill" type="button" onClick={() => setSelectedShipmentQuote(quote)}>Progress</button>
                      <button className="verify-action-pill" type="button" onClick={() => setSelectedQuote(quote)}>Verify</button>
                    </div>
                  </td>
                </tr>)}
                {filteredQuotes.length === 0 && <tr><td className="empty-row" colSpan="9">{query || statusFilter !== 'All statuses' || customerFilter !== 'All customers' ? 'No quotations match your filters.' : 'No customer quotations yet.'}</td></tr>}
              </tbody></table></div>
              <div className="table-footer"><span>Showing <strong>{filteredQuotes.length}</strong> of <strong>{quotes.length}</strong> quotations</span><div className="pagination"><button type="button" aria-label="Previous page" disabled>‹</button><button type="button" className="page-current">1</button><button type="button" aria-label="Next page" disabled>›</button></div></div>
          </article>}

          {activeNav === 'Customer Details' && <article className="panel users-panel admin-page-panel" id="users">
              <div className="panel-heading">
                <div>
                  <h2>Customer accounts & access management</h2>
                  <p>View registered accounts, filter customer quotations, and permanently delete accounts.</p>
                </div>
                <button className="secondary-button" type="button" onClick={() => { setAccountNotice(''); setShowAccountForm(true) }}>
                  <Icon name="plus" size={14} /> Add customer
                </button>
              </div>
              <div className="table-toolbar">
                <div className="search-field">
                  <Icon name="search" size={17} />
                  <input
                    type="search"
                    placeholder="Search users by name, email, or role..."
                    value={userSearchQuery}
                    onChange={(e) => setUserSearchQuery(e.target.value)}
                  />
                </div>
              </div>
              <div className="table-scroll">
                <table>
                  <thead>
                    <tr>
                      <th>USER ID</th>
                      <th>FULL NAME & EMAIL</th>
                      <th>ROLE</th>
                      <th>REGISTERED</th>
                      <th>QUOTES</th>
                      <th>ADMIN ACTIONS</th>
                    </tr>
                  </thead>
                  <tbody>
                    {filteredUsers.map((u) => {
                      const latestCustomerQuote = u.role === 'user'
                        ? quotes
                          .filter((quote) => quote.customerEmail.toLowerCase() === u.email.toLowerCase())
                          .reduce((latest, quote) => !latest || quote.rawId > latest.rawId ? quote : latest, null)
                        : null
                      return <tr key={u.id}>
                        <td><strong>#{u.id}</strong></td>
                        <td className="customer-cell">
                          <span className="company-avatar">{u.full_name ? u.full_name.charAt(0) : u.email.charAt(0).toUpperCase()}</span>
                          <span>
                            <strong>{u.full_name || 'Customer'}</strong>
                            <small>{u.email}</small>
                            <small>{[u.organization, u.designation].filter(Boolean).join(' · ') || 'Organization and title not provided'}</small>
                            <small>Pronouns: {u.pronouns || 'Not provided'}</small>
                            <small>{[u.phone, u.state, u.country, u.pincode].filter(Boolean).join(' · ')}</small>
                          </span>
                        </td>
                        <td>
                          <span className={`role-pill ${u.role === 'admin' ? 'role-admin' : 'role-user'}`}>
                            {u.role === 'admin' ? '🛡️ Administrator' : '👤 Customer'}
                          </span>
                        </td>
                        <td className="date-cell">
                          <span className="date-text">{u.created_at ? u.created_at.split(' ')[0] : 'Recent'}</span>
                        </td>
                        <td>
                          <span className="badge-count">{u.total_quotes || 0} quotes</span>
                        </td>
                        <td>
                          <div className="table-action-group">
                            <button
                              type="button"
                              className="verify-action-pill pill-track"
                              onClick={() => filterQuotesByCustomer(u.email)}
                              title="Filter all quotations submitted by this user"
                            >
                              View quotes
                            </button>
                            {latestCustomerQuote && (
                              <button
                                type="button"
                                className="verify-action-pill"
                                onClick={() => downloadQuotationPdf(latestCustomerQuote, routes.find((route) => route.route_id === latestCustomerQuote.routeId))}
                                title={`Download latest quotation ${latestCustomerQuote.id} as PDF`}
                              >
                                <Icon name="download" size={12} /> PDF
                              </button>
                            )}
                            {u.id !== user.id && (
                              <button
                                type="button"
                                className="delete-user-btn"
                                onClick={() => handleDeleteUser(u.id, u.email)}
                                title="Delete this customer account"
                              >
                                <Icon name="trash" size={13} />
                              </button>
                            )}
                          </div>
                        </td>
                      </tr>
                    })}
                    {filteredUsers.length === 0 && (
                      <tr><td className="empty-row" colSpan="6">No customer accounts found.</td></tr>
                    )}
                  </tbody>
                </table>
              </div>
              <div className="table-footer">
                <span>Total <strong>{filteredUsers.length}</strong> accounts registered</span>
              </div>
          </article>}

          {activeNav === 'Supporting Documents' && <AdminCustomsDocuments />}
          {activeNav === 'Cargo Verification' && <AdminCargoVerifications />}

          {activeNav === 'Stakeholder Feedback' && <article className="panel users-panel admin-page-panel">
            <div className="panel-heading">
              <div>
                <h2>Stakeholder feedback</h2>
                <p>Review ratings and comments submitted by signed-in users.</p>
              </div>
              <div className="feedback-admin-heading-actions">
                <span className="badge-count">{feedbackRecords.length} submissions</span>
                <button className="view-all" type="button" onClick={loadFeedbackRecords} disabled={isLoadingFeedback}>
                  {isLoadingFeedback ? 'Refreshing…' : 'Refresh'}
                </button>
              </div>
            </div>
            {feedbackError && <p className="route-error" role="alert">{feedbackError}</p>}
            <div className="table-scroll">
              <table>
                <thead><tr><th>DATE</th><th>STAKEHOLDER</th><th>ROLE</th><th>RATING</th><th>COMMENT</th></tr></thead>
                <tbody>
                  {!isLoadingFeedback && feedbackRecords.map((item) => <tr key={item.id}>
                    <td className="date-cell">{item.created_at}</td>
                    <td className="customer-cell"><span>{item.full_name || 'Account user'}<small>{item.email}</small></span></td>
                    <td>{item.role === 'admin' ? 'Administrator' : 'Customer'}</td>
                    <td><strong>{item.rating} / 5</strong></td>
                    <td className="feedback-comment-cell">{item.comment}</td>
                  </tr>)}
                  {isLoadingFeedback && <tr><td className="empty-row" colSpan="5">Loading customer reports…</td></tr>}
                  {!isLoadingFeedback && !feedbackRecords.length && <tr><td className="empty-row" colSpan="5">{feedbackError ? 'Customer reports could not be loaded.' : 'No customer reports or feedback have been submitted.'}</td></tr>}
                </tbody>
              </table>
            </div>
          </article>}

          {activeNav === 'Routes' && <article className="panel routes-panel admin-page-panel" id="routes">
              <div className="panel-heading"><div><h2>Route & inventory management</h2><p>Add, update, and remove shipping routes. Changes are saved to the route CSV.</p></div><button className="secondary-button" type="button" onClick={() => { setEditingRouteId(''); setRouteForm({ route_id: '', origin: '', destination: '', distance_nm: '', transit_days: '', transshipments: '0', route_type: 'Standard', base_freight_usd: '' }); setRouteError(''); setRouteNotice('') }}><Icon name="plus" size={15} /> Add route</button></div>
              {routeNotice && <p className="account-notice route-notice" role="status">{routeNotice}</p>}
              {routeError && <p className="route-error" role="alert">{routeError}</p>}
              {routeForm && <form className="route-management-form" onSubmit={saveRoute}>
                <div className="route-form-heading"><strong>{editingRouteId ? `Edit route ${editingRouteId}` : 'Add a route'}</strong><button className="view-all" type="button" onClick={() => { setRouteForm(null); setEditingRouteId('') }}>Cancel</button></div>
                <div className="route-form-grid">
                  {[
                    ['route_id', 'Route ID', 'text'],
                    ['origin', 'Origin', 'text'],
                    ['destination', 'Destination', 'text'],
                    ['distance_nm', 'Distance (nm)', 'number'],
                    ['transit_days', 'Transit days', 'number'],
                    ['transshipments', 'Transshipments', 'number'],
                    ['route_type', 'Route type', 'text'],
                    ['base_freight_usd', 'Freight per container (USD)', 'number'],
                  ].map(([field, label, type]) => <label key={field}>{label}<input
                    type={type}
                    min={type === 'number' ? (field === 'transshipments' ? '0' : '1') : undefined}
                    step={field === 'base_freight_usd' ? '0.01' : '1'}
                    required
                    value={routeForm[field]}
                    disabled={field === 'route_id' && Boolean(editingRouteId)}
                    onChange={(event) => setRouteForm((current) => ({ ...current, [field]: event.target.value }))}
                  /></label>)}
                </div>
                <button className="primary-button" type="submit" disabled={isSavingRoute}>{isSavingRoute ? 'Saving…' : editingRouteId ? 'Save changes' : 'Add route'}</button>
              </form>}
              <div className="route-map-heading">
                <strong>Route network</strong>
                <span>
                  {routeSearchQuery.trim()
                    ? `All ${routePortCount} ports · Showing ${Math.min(filteredRoutes.length, 12)} of ${filteredRoutes.length} matches`
                    : `All ${routePortCount} ports · Click a port or search to view up to 12 routes`}
                </span>
              </div>
              <Suspense fallback={<div className="route-map admin-osm-route-map map-loading">Loading map…</div>}>
                <RouteMap
                  routes={routeSearchQuery.trim() ? filteredRoutes.slice(0, 12) : []}
                  markerRoutes={routes}
                  interactivePorts
                  className="admin-osm-route-map"
                />
              </Suspense>
              <div className="route-list">
                {routeLanes.map((route) => <div className="route-item" key={route.route_id}><span className="route-symbol"><Icon name="ship" size={16} /></span><div className="route-info"><strong>{route.origin} <span>→</span> {route.destination}</strong><small>{route.distance_nm.toLocaleString()} nm <i /> {route.transit_days} days <i /> {route.carrier || 'Carrier not provided'}</small></div><span className="route-status"><i /> CSV data</span></div>)}
              </div>
              <div className="route-catalog-heading">
                <strong>Route catalog</strong>
                <div className="route-catalog-tools">
                  <label className="search-field route-catalog-search"><Icon name="search" size={14} /><input type="search" placeholder="Search routes..." aria-label="Search routes by ID, origin, destination or carrier" value={routeSearchQuery} onChange={(event) => setRouteSearchQuery(event.target.value)} /></label>
                  <span>{filteredRoutes.length} of {routes.length} routes</span>
                </div>
              </div>
              <div className="route-catalog-scroll"><table className="route-catalog-table">
                <thead><tr><th>ROUTE</th><th>DISTANCE</th><th>TRANSIT</th><th>STOPS</th><th>TYPE</th><th>FREIGHT / CONTAINER</th><th>ACTIONS</th></tr></thead>
                <tbody>{filteredRoutes.map((route) => <tr key={route.route_id}>
                  <td><strong>{route.route_id}</strong><small>{route.origin} → {route.destination}</small></td>
                  <td>{route.distance_nm.toLocaleString()} nm</td>
                  <td>{route.transit_days} days</td>
                  <td>{route.transshipments}</td>
                  <td>{route.route_type}</td>
                  <td>${route.base_freight_usd.toLocaleString()}</td>
                  <td><div className="table-action-group"><button className="verify-action-pill" type="button" onClick={() => startRouteEdit(route)}>Edit</button><button className="delete-user-btn" type="button" aria-label={`Delete ${route.route_id}`} onClick={() => removeRoute(route)}><Icon name="trash" size={13} /></button></div></td>
                </tr>)}
                {!filteredRoutes.length && <tr><td className="empty-row" colSpan="7">{routes.length ? 'No routes match your search.' : 'No routes are currently available.'}</td></tr>}</tbody>
              </table></div>
          </article>}
          {activeNav === 'Pricing Management' && <article className="panel routes-panel admin-page-panel" id="pricing-management">
              <div className="panel-heading">
                <div><h2>Pricing management</h2><p>Add, update, and remove pricing records. Changes are saved to pricing.csv and apply to future route prices and quotations.</p></div>
                <button
                  className="secondary-button"
                  type="button"
                  disabled={!routesWithoutPricing.length}
                  onClick={() => {
                    const usedIds = pricingRecords
                      .map((record) => Number(record.pricing_id.replace(/^\D+/, '')))
                      .filter(Number.isFinite)
                    const nextId = `P${String(Math.max(0, ...usedIds) + 1).padStart(3, '0')}`
                    setEditingPricingId('')
                    setPricingForm({
                      pricing_id: nextId,
                      route_id: routesWithoutPricing[0]?.route_id || '',
                      fuel_surcharge_usd: '0',
                      port_charge_usd: '0',
                      demand_factor: '1',
                      risk_surcharge_usd: '0',
                      target_margin_percent: '15',
                    })
                    setPricingError('')
                    setPricingNotice('')
                  }}
                ><Icon name="plus" size={15} /> Add pricing</button>
              </div>
              {pricingNotice && <p className="account-notice route-notice" role="status">{pricingNotice}</p>}
              {pricingError && <p className="route-error" role="alert">{pricingError}</p>}
              {pricingForm && <form className="route-management-form" onSubmit={savePricing}>
                <div className="route-form-heading">
                  <strong>{editingPricingId ? `Edit pricing ${editingPricingId}` : 'Add pricing record'}</strong>
                  <button className="view-all" type="button" onClick={() => { setPricingForm(null); setEditingPricingId('') }}>Cancel</button>
                </div>
                <div className="route-form-grid">
                  <label>Pricing ID<input
                    type="text"
                    required
                    pattern="[A-Za-z0-9_-]+"
                    maxLength="20"
                    value={pricingForm.pricing_id}
                    disabled={Boolean(editingPricingId)}
                    onChange={(event) => setPricingForm((current) => ({ ...current, pricing_id: event.target.value }))}
                  /></label>
                  <label>Route<select
                    required
                    value={pricingForm.route_id}
                    disabled={Boolean(editingPricingId)}
                    onChange={(event) => setPricingForm((current) => ({ ...current, route_id: event.target.value }))}
                  >
                    <option value="" disabled>Select a route</option>
                    {(editingPricingId ? routes : routesWithoutPricing).map((route) => (
                      <option key={route.route_id} value={route.route_id}>{route.route_id} · {route.origin} → {route.destination}</option>
                    ))}
                  </select></label>
                  {[
                    ['fuel_surcharge_usd', 'Fuel surcharge (USD)', '0'],
                    ['port_charge_usd', 'Port charge (USD)', '0'],
                    ['demand_factor', 'Demand factor', '0.01'],
                    ['risk_surcharge_usd', 'Risk surcharge (USD)', '0'],
                    ['target_margin_percent', 'Target margin (%)', '0.01'],
                  ].map(([field, label, step]) => <label key={field}>{label}<input
                    type="number"
                    min={field === 'demand_factor' ? '0.01' : '0'}
                    max={field === 'target_margin_percent' ? '99.99' : undefined}
                    step={step}
                    required
                    value={pricingForm[field]}
                    onChange={(event) => setPricingForm((current) => ({ ...current, [field]: event.target.value }))}
                  /></label>)}
                </div>
                <button className="primary-button" type="submit" disabled={isSavingPricing}>{isSavingPricing ? 'Saving…' : editingPricingId ? 'Save changes' : 'Add pricing'}</button>
              </form>}
              <div className="route-catalog-heading">
                <strong>Pricing catalog</strong>
                <div className="route-catalog-tools">
                  <label className="search-field route-catalog-search"><Icon name="search" size={14} /><input type="search" placeholder="Search pricing..." aria-label="Search pricing by ID, route, surcharge or margin" value={pricingSearchQuery} onChange={(event) => setPricingSearchQuery(event.target.value)} /></label>
                  <span>{filteredPricingRecords.length} of {pricingRecords.length} records</span>
                </div>
              </div>
              <div className="route-catalog-scroll"><table className="route-catalog-table">
                <thead><tr><th>PRICING ID</th><th>ROUTE</th><th>FUEL</th><th>PORT</th><th>DEMAND</th><th>RISK</th><th>TARGET MARGIN</th><th>ACTIONS</th></tr></thead>
                <tbody>{filteredPricingRecords.map((record) => {
                  const route = routes.find((item) => item.route_id === record.route_id)
                  return <tr key={record.pricing_id}>
                    <td><strong>{record.pricing_id}</strong></td>
                    <td>{record.route_id}<small>{route ? `${route.origin} → ${route.destination}` : 'Route unavailable'}</small></td>
                    <td>{formatUsd(record.fuel_surcharge_usd)}</td>
                    <td>{formatUsd(record.port_charge_usd)}</td>
                    <td>{record.demand_factor.toFixed(2)}</td>
                    <td>{formatUsd(record.risk_surcharge_usd)}</td>
                    <td>{record.target_margin_percent.toFixed(2)}%</td>
                    <td><div className="table-action-group"><button className="verify-action-pill" type="button" onClick={() => startPricingEdit(record)}>Edit</button><button className="delete-user-btn" type="button" aria-label={`Delete pricing ${record.pricing_id}`} onClick={() => removePricing(record)}><Icon name="trash" size={13} /></button></div></td>
                  </tr>
                })}
                {!filteredPricingRecords.length && <tr><td className="empty-row" colSpan="8">{pricingError ? 'Pricing catalog could not be loaded.' : pricingRecords.length ? 'No pricing records match your search.' : 'No pricing records are currently available.'}</td></tr>}</tbody>
              </table></div>
          </article>}

          {activeNav === 'Weather Management' && <article className="panel routes-panel admin-page-panel" id="weather-management">
              <div className="panel-heading">
                <div><h2>Weather management</h2><p>Add, update, and remove weather records. Changes are saved to weather.csv and used for live route assessments.</p></div>
                <button
                  className="secondary-button"
                  type="button"
                  disabled={!routesWithoutWeather.length}
                  onClick={() => {
                    const usedIds = weatherRecords
                      .map((record) => Number(record.weather_id.replace(/^\D+/, '')))
                      .filter(Number.isFinite)
                    const nextId = `W${String(Math.max(0, ...usedIds) + 1).padStart(3, '0')}`
                    setEditingWeatherId('')
                    setWeatherForm({
                      weather_id: nextId,
                      route_id: routesWithoutWeather[0]?.route_id || '',
                      region: '',
                      wind_speed_knots: '0',
                      wave_height_m: '0',
                      visibility_km: '10',
                      storm_probability: '0',
                      weather_condition: 'Good',
                    })
                    setWeatherError('')
                    setWeatherNotice('')
                  }}
                ><Icon name="plus" size={15} /> Add weather</button>
              </div>
              {weatherNotice && <p className="account-notice route-notice" role="status">{weatherNotice}</p>}
              {weatherError && <p className="route-error" role="alert">{weatherError}</p>}
              {weatherForm && <form className="route-management-form" onSubmit={saveWeather}>
                <div className="route-form-heading">
                  <strong>{editingWeatherId ? `Edit weather ${editingWeatherId}` : 'Add weather record'}</strong>
                  <button className="view-all" type="button" onClick={() => { setWeatherForm(null); setEditingWeatherId('') }}>Cancel</button>
                </div>
                <div className="route-form-grid">
                  <label>Weather ID<input
                    type="text"
                    required
                    pattern="[A-Za-z0-9_-]+"
                    maxLength="20"
                    value={weatherForm.weather_id}
                    disabled={Boolean(editingWeatherId)}
                    onChange={(event) => setWeatherForm((current) => ({ ...current, weather_id: event.target.value }))}
                  /></label>
                  <label>Route<select
                    required
                    value={weatherForm.route_id}
                    disabled={Boolean(editingWeatherId)}
                    onChange={(event) => setWeatherForm((current) => ({ ...current, route_id: event.target.value }))}
                  >
                    <option value="" disabled>Select a route</option>
                    {(editingWeatherId ? routes : routesWithoutWeather).map((route) => (
                      <option key={route.route_id} value={route.route_id}>{route.route_id} · {route.origin} → {route.destination}</option>
                    ))}
                  </select></label>
                  <label>Region<input
                    type="text"
                    required
                    maxLength="120"
                    value={weatherForm.region}
                    onChange={(event) => setWeatherForm((current) => ({ ...current, region: event.target.value }))}
                  /></label>
                  <label>Weather condition<select
                    required
                    value={weatherForm.weather_condition}
                    onChange={(event) => setWeatherForm((current) => ({ ...current, weather_condition: event.target.value }))}
                  >
                    <option>Good</option>
                    <option>Moderate</option>
                    <option>Stormy</option>
                  </select></label>
                  {[
                    ['wind_speed_knots', 'Wind speed (knots)', '0', '1000000'],
                    ['wave_height_m', 'Wave height (m)', '0', '1000'],
                    ['visibility_km', 'Visibility (km)', '0', '1000'],
                    ['storm_probability', 'Storm probability (%)', '0', '100'],
                  ].map(([field, label, min, max]) => <label key={field}>{label}<input
                    type="number"
                    min={min}
                    max={max}
                    step="0.1"
                    required
                    value={weatherForm[field]}
                    onChange={(event) => setWeatherForm((current) => ({ ...current, [field]: event.target.value }))}
                  /></label>)}
                </div>
                <button className="primary-button" type="submit" disabled={isSavingWeather}>{isSavingWeather ? 'Saving…' : editingWeatherId ? 'Save changes' : 'Add weather'}</button>
              </form>}
              <div className="route-catalog-heading">
                <strong>Weather catalog</strong>
                <div className="route-catalog-tools">
                  <label className="search-field route-catalog-search"><Icon name="search" size={14} /><input type="search" placeholder="Search weather..." aria-label="Search weather by ID, route, region or risk" value={weatherSearchQuery} onChange={(event) => setWeatherSearchQuery(event.target.value)} /></label>
                  <span>{filteredWeatherRecords.length} of {weatherRecords.length} records</span>
                </div>
              </div>
              <div className="route-catalog-scroll"><table className="route-catalog-table">
                <thead><tr><th>WEATHER ID</th><th>ROUTE</th><th>REGION</th><th>CONDITION</th><th>WIND</th><th>WAVE</th><th>VISIBILITY</th><th>STORM</th><th>RISK</th><th>ACTIONS</th></tr></thead>
                <tbody>{filteredWeatherRecords.map((record) => {
                  const route = routes.find((item) => item.route_id === record.route_id)
                  return <tr key={record.weather_id}>
                    <td><strong>{record.weather_id}</strong></td>
                    <td>{record.route_id}<small>{route ? `${route.origin} → ${route.destination}` : 'Route unavailable'}</small></td>
                    <td>{record.region}</td>
                    <td>{record.weather_condition}</td>
                    <td>{record.wind_speed_knots.toFixed(1)} kn</td>
                    <td>{record.wave_height_m.toFixed(1)} m</td>
                    <td>{record.visibility_km.toFixed(1)} km</td>
                    <td>{record.storm_probability.toFixed(1)}%</td>
                    <td><strong>{record.weather_risk}</strong><small>{record.risk_points} points</small></td>
                    <td><div className="table-action-group"><button className="verify-action-pill" type="button" onClick={() => startWeatherEdit(record)}>Edit</button><button className="delete-user-btn" type="button" aria-label={`Delete weather ${record.weather_id}`} onClick={() => removeWeather(record)}><Icon name="trash" size={13} /></button></div></td>
                  </tr>
                })}
                {!filteredWeatherRecords.length && <tr><td className="empty-row" colSpan="10">{weatherError ? 'Weather catalog could not be loaded.' : weatherRecords.length ? 'No weather records match your search.' : 'No weather records are currently available.'}</td></tr>}</tbody>
              </table></div>
          </article>}

          {activeNav === 'My profile' && <article className="panel admin-profile-panel admin-page-panel">
            <div className="panel-heading"><div><h2>Administrator profile</h2><p>Your account identity and contact information.</p></div><button className="secondary-button profile-edit-button" type="button" onClick={() => setShowProfileEditor(true)}>Edit profile</button></div>
            <div className="admin-profile-identity"><span className="profile-avatar">{displayName.charAt(0).toUpperCase()}</span><div><strong>{displayName}</strong><span>{user.email}</span><small>Administrator</small></div></div>
            <div className="profile-details-grid admin-profile-grid">
              <div><span>Organization</span><strong>{user.organization || 'Not provided'}</strong></div>
              <div><span>Designation</span><strong>{user.designation || 'Not provided'}</strong></div>
              <div><span>Phone</span><strong>{user.phone || 'Not provided'}</strong></div>
              <div><span>Country</span><strong>{user.country || 'Not provided'}</strong></div>
              <div><span>State / province</span><strong>{user.state || 'Not provided'}</strong></div>
              <div><span>Postal / ZIP code</span><strong>{user.pincode || 'Not provided'}</strong></div>
              <div className="profile-address"><span>Address</span><strong>{user.address || 'Not provided'}</strong></div>
            </div>
          </article>}
          {activeNav === 'Dashboard' && <footer className="dashboard-footer"><span>AMFO OPERATIONS PLATFORM <i /> ALL SYSTEMS OPERATIONAL</span><span>ROUTE & STATUS TRACKING ACTIVE</span></footer>}
        </div>
      </div>

      {showQuoteForm && <QuotationDialog routes={routes} customers={customerAccounts} onClose={() => setShowQuoteForm(false)} onSubmit={addQuote} />}
      {showAccountForm && <AccountDialog onClose={() => setShowAccountForm(false)} onSubmit={createCustomerAccount} />}
      {showProfileEditor && <ProfileEditor user={user} onClose={() => setShowProfileEditor(false)} onSave={onProfileUpdate} />}
      {selectedShipmentQuote && <ShipmentStatusDialog quote={selectedShipmentQuote} onClose={() => setSelectedShipmentQuote(null)} onUpdateStatus={updateShipmentStatus} />}
      {selectedQuote && <QuotationDetailModal key={selectedQuote.rawId} quote={selectedQuote} onClose={() => setSelectedQuote(null)} onUpdateStatus={updateQuoteStatus} onUpdateCustomsStatus={updateQuoteCustomsStatus} />}
      {trackingQuote && <RouteTrackerModal quote={trackingQuote} onClose={() => setTrackingQuote(null)} />}
    </main>
  )
}

function App() {
  const [user, setUser] = useState(null)
  const [isLoading, setIsLoading] = useState(true)
  const [authError, setAuthError] = useState('')
  const [authNotice, setAuthNotice] = useState('')

  useEffect(() => {
    const controller = new AbortController()
    apiRequest('/api/auth/me', { signal: controller.signal })
      .then((result) => setUser(result.user))
      .catch((error) => {
        if (error.name !== 'AbortError' && error.status !== 401) {
          setAuthError(error.message)
        }
      })
      .finally(() => setIsLoading(false))
    return () => controller.abort()
  }, [])

  async function signOut() {
    try {
      await apiRequest('/api/auth/logout', { method: 'POST' })
    } catch (error) {
      if (error.status !== 401) throw error
    }
    if (user?.email) {
      const email = user.email.toLowerCase()
      window.sessionStorage.removeItem(`amfo.customer-page.${email}`)
      window.sessionStorage.removeItem(`amfo.admin-page.${email}`)
    }
    setUser(null)
    setAuthNotice('You have signed out successfully.')
  }

  async function updateProfile(profile) {
    const result = await apiRequest('/api/auth/profile', {
      method: 'PATCH',
      body: JSON.stringify(profile),
    })
    setUser(result.user)
    return result.user
  }

  if (isLoading) {
    return <main className="auth-loading" role="status">Connecting to AMFO…</main>
  }

  return user
    ? user.role === 'admin'
      ? <Dashboard user={user} onLogout={signOut} onProfileUpdate={updateProfile} authNotice={authNotice} />
      : <CustomerPortal user={user} onLogout={signOut} onProfileUpdate={updateProfile} authNotice={authNotice} />
    : <Login
      initialError={authError}
      successMessage={authNotice}
      onLogin={(authenticatedUser, message) => {
        setUser(authenticatedUser)
        setAuthError('')
        setAuthNotice(message)
      }}
    />
}

export default App
