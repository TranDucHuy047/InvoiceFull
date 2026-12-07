import { getCurrencies } from '../services/api';

// Danh mục 34 đơn vị tiền tệ toàn cầu & khu vực (khớp 1-1 với Backend currency_service.py)
export const CURRENCY_LIST = [
  { code: 'VND', symbol: 'đ', name: 'Việt Nam Đồng', country: 'Việt Nam', decimals: 0, defaultRateToVnd: 1, symbolPosition: 'after' },
  { code: 'USD', symbol: '$', name: 'Đô la Mỹ', country: 'Hoa Kỳ', decimals: 2, defaultRateToVnd: 25450, symbolPosition: 'before' },
  { code: 'EUR', symbol: '€', name: 'Euro', country: 'Liên minh Châu Âu', decimals: 2, defaultRateToVnd: 27600, symbolPosition: 'before' },
  { code: 'GBP', symbol: '£', name: 'Bảng Anh', country: 'Vương quốc Anh', decimals: 2, defaultRateToVnd: 32300, symbolPosition: 'before' },
  { code: 'MYR', symbol: 'RM', name: 'Ringgit Malaysia', country: 'Malaysia', decimals: 2, defaultRateToVnd: 5750, symbolPosition: 'before' },
  { code: 'SGD', symbol: 'S$', name: 'Đô la Singapore', country: 'Singapore', decimals: 2, defaultRateToVnd: 19000, symbolPosition: 'before' },
  { code: 'THB', symbol: '฿', name: 'Baht Thái Lan', country: 'Thái Lan', decimals: 2, defaultRateToVnd: 745, symbolPosition: 'before' },
  { code: 'JPY', symbol: '¥', name: 'Yên Nhật', country: 'Nhật Bản', decimals: 0, defaultRateToVnd: 168, symbolPosition: 'before' },
  { code: 'KRW', symbol: '₩', name: 'Won Hàn Quốc', country: 'Hàn Quốc', decimals: 0, defaultRateToVnd: 18.5, symbolPosition: 'before' },
  { code: 'CNY', symbol: '¥', name: 'Nhân dân tệ', country: 'Trung Quốc', decimals: 2, defaultRateToVnd: 3520, symbolPosition: 'before' },
  { code: 'TWD', symbol: 'NT$', name: 'Đô la Đài Loan', country: 'Đài Loan', decimals: 2, defaultRateToVnd: 790, symbolPosition: 'before' },
  { code: 'HKD', symbol: 'HK$', name: 'Đô la Hồng Kông', country: 'Hồng Kông', decimals: 2, defaultRateToVnd: 3260, symbolPosition: 'before' },
  { code: 'AUD', symbol: 'A$', name: 'Đô la Úc', country: 'Úc', decimals: 2, defaultRateToVnd: 16600, symbolPosition: 'before' },
  { code: 'CAD', symbol: 'C$', name: 'Đô la Canada', country: 'Canada', decimals: 2, defaultRateToVnd: 18200, symbolPosition: 'before' },
  { code: 'CHF', symbol: 'CHF', name: 'Franc Thụy Sĩ', country: 'Thụy Sĩ', decimals: 2, defaultRateToVnd: 28900, symbolPosition: 'before' },
  { code: 'NZD', symbol: 'NZ$', name: 'Đô la New Zealand', country: 'New Zealand', decimals: 2, defaultRateToVnd: 15100, symbolPosition: 'before' },
  { code: 'IDR', symbol: 'Rp', name: 'Rupiah Indonesia', country: 'Indonesia', decimals: 2, defaultRateToVnd: 1.6, symbolPosition: 'before' },
  { code: 'PHP', symbol: '₱', name: 'Peso Philippines', country: 'Philippines', decimals: 2, defaultRateToVnd: 440, symbolPosition: 'before' },
  { code: 'LAK', symbol: '₭', name: 'Kip Lào', country: 'Lào', decimals: 0, defaultRateToVnd: 1.18, symbolPosition: 'after' },
  { code: 'KHR', symbol: '៛', name: 'Riel Campuchia', country: 'Campuchia', decimals: 0, defaultRateToVnd: 6.3, symbolPosition: 'after' },
  { code: 'MMK', symbol: 'Ks', name: 'Kyat Myanmar', country: 'Myanmar', decimals: 2, defaultRateToVnd: 12.1, symbolPosition: 'before' },
  { code: 'BND', symbol: 'B$', name: 'Đô la Brunei', country: 'Brunei', decimals: 2, defaultRateToVnd: 19000, symbolPosition: 'before' },
  { code: 'INR', symbol: '₹', name: 'Rupee Ấn Độ', country: 'Ấn Độ', decimals: 2, defaultRateToVnd: 302, symbolPosition: 'before' },
  { code: 'AED', symbol: 'AED', name: 'Dirham UAE', country: 'UAE', decimals: 2, defaultRateToVnd: 6930, symbolPosition: 'before' },
  { code: 'SAR', symbol: 'SAR', name: 'Riyal Ả Rập Xê Út', country: 'Ả Rập Xê Út', decimals: 2, defaultRateToVnd: 6780, symbolPosition: 'before' },
  { code: 'RUB', symbol: '₽', name: 'Rúp Nga', country: 'Nga', decimals: 2, defaultRateToVnd: 265, symbolPosition: 'after' },
  { code: 'SEK', symbol: 'kr', name: 'Krona Thụy Điển', country: 'Thụy Điển', decimals: 2, defaultRateToVnd: 2380, symbolPosition: 'after' },
  { code: 'NOK', symbol: 'kr', name: 'Krone Na Uy', country: 'Na Uy', decimals: 2, defaultRateToVnd: 2310, symbolPosition: 'after' },
  { code: 'DKK', symbol: 'kr', name: 'Krone Đan Mạch', country: 'Đan Mạch', decimals: 2, defaultRateToVnd: 3700, symbolPosition: 'after' },
  { code: 'PLN', symbol: 'zł', name: 'Zloty Ba Lan', country: 'Ba Lan', decimals: 2, defaultRateToVnd: 6350, symbolPosition: 'after' },
  { code: 'TRY', symbol: '₺', name: 'Lira Thổ Nhĩ Kỳ', country: 'Thổ Nhĩ Kỳ', decimals: 2, defaultRateToVnd: 730, symbolPosition: 'before' },
  { code: 'BRL', symbol: 'R$', name: 'Real Brazil', country: 'Brazil', decimals: 2, defaultRateToVnd: 4400, symbolPosition: 'before' },
  { code: 'MXN', symbol: 'Mex$', name: 'Peso Mexico', country: 'Mexico', decimals: 2, defaultRateToVnd: 1260, symbolPosition: 'before' },
  { code: 'ZAR', symbol: 'R', name: 'Rand Nam Phi', country: 'Nam Phi', decimals: 2, defaultRateToVnd: 1410, symbolPosition: 'before' },
];

export const CURRENCY_MAP = Object.fromEntries(CURRENCY_LIST.map((c) => [c.code, c]));

const FX_CACHE_KEY = 'invoice_ai_live_fx_rates_v1';
let _liveRates = {};

try {
  const cached = JSON.parse(sessionStorage.getItem(FX_CACHE_KEY) || '{}');
  if (cached && cached.rates && Date.now() - (cached.ts || 0) < 6 * 3600 * 1000) {
    _liveRates = cached.rates;
  }
} catch (e) {
  // ignore cache errors
}

export async function syncLiveExchangeRates(force = false) {
  try {
    const cached = JSON.parse(sessionStorage.getItem(FX_CACHE_KEY) || '{}');
    if (!force && cached && cached.rates && Date.now() - (cached.ts || 0) < 6 * 3600 * 1000) {
      _liveRates = cached.rates;
      return _liveRates;
    }
    const res = await getCurrencies();
    const list = res.data?.data?.currencies || [];
    if (Array.isArray(list) && list.length > 0) {
      const map = {};
      list.forEach((item) => {
        if (item.code && Number(item.rate_to_vnd) > 0) {
          map[item.code] = Number(item.rate_to_vnd);
        }
      });
      _liveRates = map;
      sessionStorage.setItem(FX_CACHE_KEY, JSON.stringify({ ts: Date.now(), rates: map }));
    }
  } catch (e) {
    // fallback silently to default table
  }
  return _liveRates;
}

export function normalizeCurrency(rawCode) {
  if (!rawCode) return 'VND';
  const c = String(rawCode).trim().toUpperCase();
  if (CURRENCY_MAP[c]) return c;
  const aliases = {
    'VNĐ': 'VND', Đ: 'VND', RM: 'MYR', 'S$': 'SGD', 'SG$': 'SGD', 'NT$': 'TWD',
    'HK$': 'HKD', 'A$': 'AUD', 'AU$': 'AUD', 'C$': 'CAD', 'CA$': 'CAD', 'NZ$': 'NZD',
    'US$': 'USD', $: 'USD', '€': 'EUR', '£': 'GBP', '฿': 'THB', '₩': 'KRW',
    RMB: 'CNY', '₱': 'PHP', RP: 'IDR', '₹': 'INR', '₭': 'LAK', '៛': 'KHR', '₽': 'RUB',
    '₺': 'TRY', 'R$': 'BRL', 'ZŁ': 'PLN',
  };
  return aliases[c] || 'VND';
}

export function getCurrencyMeta(code) {
  return CURRENCY_MAP[normalizeCurrency(code)] || CURRENCY_MAP.VND;
}

export function isForeignCurrency(code) {
  return normalizeCurrency(code) !== 'VND';
}

export function getDefaultExchangeRate(code) {
  const norm = normalizeCurrency(code);
  if (norm === 'VND') return 1;
  if (_liveRates[norm] && Number(_liveRates[norm]) > 0) {
    return Number(_liveRates[norm]);
  }
  return CURRENCY_MAP[norm]?.defaultRateToVnd || 1;
}

export function roundByCurrency(value, code = 'VND') {
  const num = Number(value) || 0;
  const norm = normalizeCurrency(code);
  if (norm === 'VND') return Math.round(num);
  const decimals = CURRENCY_MAP[norm]?.decimals ?? 2;
  if (decimals === 0 && Math.abs(num - Math.round(num)) < 1e-4) {
    return Math.round(num);
  }
  const factor = Math.pow(10, decimals || 2);
  return Math.round(num * factor) / factor;
}

export function convertToVnd(amount, code = 'VND', customRate = null) {
  const num = Number(amount) || 0;
  const norm = normalizeCurrency(code);
  if (norm === 'VND') return Math.round(num);
  const r = Number(customRate);
  const rate = r > 1 ? r : getDefaultExchangeRate(norm);
  return Math.round(num * rate);
}

export function getCrossExchangeRate(fromCode = 'VND', toCode = 'VND', sourceToVndOverride = null) {
  const f = normalizeCurrency(fromCode);
  const t = normalizeCurrency(toCode);
  if (f === t) return 1;

  const fromToVnd =
    Number(sourceToVndOverride) > 0 && f !== 'VND'
      ? Number(sourceToVndOverride)
      : getDefaultExchangeRate(f);
  const toToVnd = getDefaultExchangeRate(t) || 1;
  const raw = fromToVnd / toToVnd;

  if (!Number.isFinite(raw) || raw <= 0) return 1;
  if (raw >= 100) return Math.round(raw * 100) / 100;
  if (raw >= 0.1) return Math.round(raw * 10000) / 10000;
  return Number(raw.toPrecision(4));
}

export function convertBetweenCurrencies(amount, fromCode = 'VND', toCode = 'VND', customRate = null) {
  const num = Number(amount) || 0;
  const f = normalizeCurrency(fromCode);
  const t = normalizeCurrency(toCode);
  if (f === t) return roundByCurrency(num, t);
  const r = Number(customRate);
  const rate = r > 0 ? r : getCrossExchangeRate(f, t);
  return roundByCurrency(num * rate, t);
}

export function formatVND(amount) {
  return `${Math.round(Number(amount) || 0).toLocaleString('vi-VN')} đ`;
}

export function formatMoney(amount, code = 'VND') {
  const norm = normalizeCurrency(code);
  const meta = getCurrencyMeta(norm);
  const num = Number(amount) || 0;
  if (norm === 'VND') return formatVND(num);

  const isWhole = meta.decimals === 0 && Math.abs(num - Math.round(num)) < 1e-4;
  const numStr = num.toLocaleString('en-US', {
    minimumFractionDigits: isWhole ? 0 : 2,
    maximumFractionDigits: isWhole ? 0 : 2,
  });

  if (meta.symbolPosition === 'after') return `${numStr} ${meta.symbol}`;
  if (['RM', 'AED', 'SAR', 'CHF', 'Rp', 'Ks'].includes(meta.symbol)) {
    return `${meta.symbol} ${numStr}`;
  }
  return `${meta.symbol}${numStr}`;
}

export function detectClientCurrency(inv) {
  if (!inv || inv.invoice_type === 'Document/Form') return 'VND';
  const saved = normalizeCurrency(inv.currency);
  const text = `${inv.store_name || ''}\n${inv.store_address || ''}\n${inv.raw_text || ''}`;
  const low = text.toLowerCase();

  if (saved && saved !== 'VND') return saved;

  const rules = [
    ['MYR', [/\brm\s*\d/i, /\(rm\)/i, /\bmyr\b/i, /\bsdn\.?\s*bhd\b/i, /\bmalaysia\b/i, /\bselangor\b/i, /\bklang\b/i, /\bkuala lumpur\b/i]],
    ['SGD', [/\bs\$\s*\d/i, /\bsgd\b/i, /\bpte\.?\s*ltd\b/i, /\bsingapore\b/i]],
    ['THB', [/[\u0E00-\u0E7F]/, /฿/, /\bthb\b/i, /\bthailand\b/i, /\bbangkok\b/i]],
    ['KRW', [/[\uAC00-\uD7AF]/, /₩/, /\bkrw\b/i, /\bkorea\b/i, /\bseoul\b/i]],
    ['JPY', [/[\u3040-\u30FF]/, /\bjpy\b/i, /\bjapan\b/i, /\btokyo\b/i, /\bosaka\b/i]],
    ['CNY', [/\bcny\b/i, /\brmb\b/i, /\bchina\b/i, /\bbeijing\b/i, /\bshanghai\b/i]],
    ['TWD', [/\bnt\$\s*\d/i, /\btwd\b/i, /\btaiwan\b/i, /\btaipei\b/i]],
    ['HKD', [/\bhk\$\s*\d/i, /\bhkd\b/i, /\bhong\s*kong\b/i]],
    ['EUR', [/€/, /\beur\b/i, /\bgermany\b/i, /\bfrance\b/i, /\bitaly\b/i, /\bspain\b/i]],
    ['GBP', [/£/, /\bgbp\b/i, /\bunited kingdom\b/i, /\blondon\b/i]],
    ['AUD', [/\bau?\$\s*\d/i, /\baud\b/i, /\bpty\.?\s*ltd\b/i, /\baustralia\b/i, /\bsydney\b/i]],
    ['CAD', [/\bc[a]?\$\s*\d/i, /\bcad\b/i, /\bcanada\b/i, /\btoronto\b/i]],
    ['IDR', [/\brp\.?\s*\d/i, /\bidr\b/i, /\bindonesia\b/i, /\bjakarta\b/i]],
    ['PHP', [/₱/, /\bphp\b/i, /\bphilippines\b/i, /\bmanila\b/i]],
    ['INR', [/₹/, /\binr\b/i, /\bindia\b/i, /\bmumbai\b/i]],
    ['AED', [/\baed\b/i, /\bdubai\b/i, /\buae\b/i]],
    ['CHF', [/\bchf\b/i, /\bswitzerland\b/i, /\bzurich\b/i]],
    ['RUB', [/₽/, /[\u0400-\u04FF]/, /\brub\b/i, /\brussia\b/i]],
    ['USD', [/\busd\b/i, /\bus\$\s*\d/i, /\bunited states\b/i, /\bu\.s\.a\b/i]],
  ];

  for (const [code, patterns] of rules) {
    if (patterns.some((p) => p.test(text) || p.test(low))) return code;
  }
  if ((text.includes('¥') || text.includes('￥'))) return 'JPY';
  if (text.includes('$') && !low.includes('việt nam') && !low.includes('vnđ')) return 'USD';
  return 'VND';
}

export function getInvoiceExchangeRate(inv) {
  const code = detectClientCurrency(inv);
  if (code === 'VND') return 1;
  const r = Number(inv?.exchange_rate);
  return r > 1 ? r : getDefaultExchangeRate(code);
}

export function getInvoiceVndAmount(inv) {
  if (!inv || inv.invoice_type === 'Document/Form') return 0;
  const code = detectClientCurrency(inv);
  if (code === 'VND') return Math.round(Number(inv.total_amount) || 0);
  const savedVnd = Number(inv.total_amount_vnd);
  if (savedVnd > 0) return Math.round(savedVnd);
  return convertToVnd(inv.total_amount, code, getInvoiceExchangeRate(inv));
}

export function formatInvoiceAmountWithVnd(inv) {
  const code = detectClientCurrency(inv);
  const amt = Number(inv?.total_amount) || 0;
  if (code === 'VND') return formatVND(amt);
  const rate = getInvoiceExchangeRate(inv);
  const vnd = getInvoiceVndAmount(inv);
  return `${formatMoney(amt, code)} (≈ ${formatVND(vnd || convertToVnd(amt, code, rate))})`;
}
