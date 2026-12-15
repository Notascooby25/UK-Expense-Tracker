import React, { useState, useEffect, useCallback, useMemo, useRef } from 'react';
import {
  Search,
  Download,
  FileSpreadsheet,
  Filter,
  Save,
  Trash2,
  ChevronLeft,
  ChevronRight,
  ChevronDown,
  ChevronUp,
  CheckCircle2,
  RefreshCw,
  X,
  AlertCircle,
  Tag,
  Repeat,
  TableProperties,
  Plus,
  RotateCcw,
  AlertTriangle,
} from 'lucide-react';
import { api, isStaleRowError, rowFingerprint } from '../api';
import {
  AccountScope,
  AppSettings,
  FilterPreset,
  TransactionRow,
  TransactionSummary,
  TransactionsFilterHandoff,
} from '../types';

function formatGBP(val: number): string {
  const absStr = Math.abs(val).toLocaleString('en-GB', {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  });
  return val < 0 ? `-£${absStr}` : `£${absStr}`;
}

const DEFAULT_SA_COLUMNS = [
  'Stock',
  'Vehicle Expenses > Fuel',
  'Vehicle Expenses > Repairs',
  'Vehicle Expenses > Licence',
  'Vehicle Expenses > Others',
  'Subscriptions',
  'Meter Rental',
  'Tools / P-Clothing',
  'Accountancy / VAT',
  'Office Accommodation',
  'IT, Equipment or Repairs',
  'Websites / Software',
  'Telephone / Postage',
  'Mobile Phone',
  'Travelling / Subsistence',
  'Health Insurance',
  'Clerical Assistance',
  'Printing / Stationery',
  'Advert & Promotions',
  'Education',
  'Bank Charges',
  'Charity Donations',
  'HP Interest',
  'HP Payment',
];

interface TransactionsPageProps {
  scope: AccountScope;
  masterCategories: string[];
  masterBanks: string[];
  financialYears: string[];
  savedFilters: Record<string, FilterPreset>;
  onSavedFiltersChange: (presets: Record<string, FilterPreset>) => void;
  settings: AppSettings;
  onSettingsUpdated: (settings: AppSettings) => void;
  initialFilters?: TransactionsFilterHandoff | null;
  onClearInitialFilters?: () => void;
}

export const TransactionsPage: React.FC<TransactionsPageProps> = ({
  scope,
  masterCategories,
  masterBanks,
  financialYears,
  savedFilters,
  onSavedFiltersChange,
  settings,
  onSettingsUpdated,
  initialFilters,
  onClearInitialFilters,
}) => {
  // Filter states
  const [search, setSearch] = useState('');
  const [notes, setNotes] = useState('');
  const [bank, setBank] = useState(
    initialFilters?.bank && initialFilters.bank !== 'All Banks' ? initialFilters.bank : 'All'
  );
  const [selectedCategories, setSelectedCategories] = useState<string[]>(() => {
    if (initialFilters?.category && initialFilters.category !== 'All') {
      return [initialFilters.category];
    }
    return [];
  });
  const [categoryDropdownOpen, setCategoryDropdownOpen] = useState(false);
  const [categorySearchQuery, setCategorySearchQuery] = useState('');
  const categoryDropdownRef = useRef<HTMLDivElement>(null);

  const [transactionType, setTransactionType] = useState('Both');
  const [oneOffFilter, setOneOffFilter] = useState<'All' | 'One-Off' | 'Regular'>(() => {
    if (initialFilters?.is_exceptional === true) return 'One-Off';
    if (initialFilters?.is_exceptional === false) return 'Regular';
    return 'All';
  });
  const [subscriptionFilter, setSubscriptionFilter] = useState<
    'All' | 'Subscriptions' | 'Non-Subscriptions'
  >(() => {
    if (initialFilters?.is_subscription === true) return 'Subscriptions';
    if (initialFilters?.is_subscription === false) return 'Non-Subscriptions';
    return 'All';
  });
  const [financialYear, setFinancialYear] = useState(initialFilters?.financial_year || 'All');
  const [dateFrom, setDateFrom] = useState(initialFilters?.date_from || '');
  const [dateTo, setDateTo] = useState(initialFilters?.date_to || '');
  const [months, setMonths] = useState<string[]>(initialFilters?.months || []);

  // Pagination states
  const [pageSize, setPageSize] = useState(100);
  const [currentPage, setCurrentPage] = useState(1);
  const [totalRows, setTotalRows] = useState(0);

  // Data states
  const [rows, setRows] = useState<TransactionRow[]>([]);
  const [summary, setSummary] = useState<TransactionSummary | null>(null);
  const [showCategoryBreakdown, setShowCategoryBreakdown] = useState(() =>
    Boolean(initialFilters?.category && initialFilters.category !== 'All')
  );
  const prevSelectedCountRef = useRef(selectedCategories.length);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // Bulk selection states
  const [selectedIds, setSelectedIds] = useState<Set<number>>(new Set());
  const [lastSelectedIndex, setLastSelectedIndex] = useState<number | null>(null);

  // Save indicator / status
  const [saveStatus, setSaveStatus] = useState<string | null>(null);

  // Self-Assessment Sheet Mapping state
  const [showSheetMapping, setShowSheetMapping] = useState(false);
  const [mappingViewMode, setMappingViewMode] = useState<'filtered' | 'all'>('filtered');
  const [newSaColumn, setNewSaColumn] = useState('');
  const [savingSheetMapping, setSavingSheetMapping] = useState(false);
  const [saColumns, setSaColumns] = useState<string[]>(
    settings.sa_columns ?? DEFAULT_SA_COLUMNS
  );
  const [saCategoryMap, setSaCategoryMap] = useState<Record<string, string>>(
    settings.sa_category_map ?? {}
  );

  useEffect(() => {
    setSaColumns(settings.sa_columns ?? DEFAULT_SA_COLUMNS);
    setSaCategoryMap(settings.sa_category_map ?? {});
  }, [settings]);

  const saColumnSet = useMemo(() => new Set(saColumns), [saColumns]);

  const unmappedFilteredCategories = useMemo(() => {
    if (!summary) return [];
    return summary.by_category
      .map((c) => c.category)
      .filter((cat) => {
        const mapped = saCategoryMap[cat];
        return !mapped || !saColumnSet.has(mapped);
      });
  }, [summary, saCategoryMap, saColumnSet]);

  const mappingCategoriesToDisplay = useMemo(() => {
    if (mappingViewMode === 'filtered' && summary && summary.by_category.length > 0) {
      return summary.by_category.map((c) => c.category);
    }
    return Array.from(new Set([...masterCategories, ...Object.keys(saCategoryMap)])).sort((a, b) =>
      a.localeCompare(b)
    );
  }, [mappingViewMode, summary, masterCategories, saCategoryMap]);

  const persistSheetSettings = async (patch: Partial<AppSettings>, statusMsg: string) => {
    setSavingSheetMapping(true);
    try {
      const res = await api.updateSettings(scope, patch);
      onSettingsUpdated(res.settings);
      setSaveStatus(statusMsg);
      setTimeout(() => setSaveStatus(null), 2500);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to save sheet mapping');
    } finally {
      setSavingSheetMapping(false);
    }
  };

  const handleMapCategory = async (categoryName: string, columnHeading: string) => {
    const nextMap = { ...saCategoryMap };
    if (columnHeading) {
      nextMap[categoryName] = columnHeading;
    } else {
      delete nextMap[categoryName];
    }
    setSaCategoryMap(nextMap);
    await persistSheetSettings({ sa_category_map: nextMap }, `Mapped "${categoryName}"`);
  };

  const handleAddSaColumn = async () => {
    const trimmed = newSaColumn.trim();
    if (!trimmed) return;
    if (saColumns.includes(trimmed)) {
      setNewSaColumn('');
      return;
    }
    const nextCols = [...saColumns, trimmed];
    setSaColumns(nextCols);
    setNewSaColumn('');
    await persistSheetSettings({ sa_columns: nextCols }, `Added column "${trimmed}"`);
  };

  const handleRemoveSaColumn = async (colToRemove: string) => {
    const nextCols = saColumns.filter((c) => c !== colToRemove);
    const nextMap = { ...saCategoryMap };
    for (const [k, v] of Object.entries(nextMap)) {
      if (v === colToRemove) delete nextMap[k];
    }
    setSaColumns(nextCols);
    setSaCategoryMap(nextMap);
    await persistSheetSettings(
      { sa_columns: nextCols, sa_category_map: nextMap },
      `Removed column "${colToRemove}"`
    );
  };

  const handleResetSaColumns = async () => {
    setSaColumns(DEFAULT_SA_COLUMNS);
    await persistSheetSettings(
      { sa_columns: DEFAULT_SA_COLUMNS },
      'Reset sheet columns to defaults'
    );
  };

  // Preset management modal / state
  const [selectedPresetName, setSelectedPresetName] = useState('');
  const [newPresetName, setNewPresetName] = useState('');
  const [showSavePresetModal, setShowSavePresetModal] = useState(false);

  // Bulk action values
  const [bulkCategory, setBulkCategory] = useState('');
  const [bulkType, setBulkType] = useState('');

  // Auto-expand category totals table when selecting categories (e.g. for Self-Assessment)
  useEffect(() => {
    if (selectedCategories.length > 0 && prevSelectedCountRef.current === 0) {
      setShowCategoryBreakdown(true);
    }
    prevSelectedCountRef.current = selectedCategories.length;
  }, [selectedCategories.length]);

  // Close category dropdown on outside click
  useEffect(() => {
    const handleClickOutside = (event: MouseEvent) => {
      if (
        categoryDropdownRef.current &&
        !categoryDropdownRef.current.contains(event.target as Node)
      ) {
        setCategoryDropdownOpen(false);
      }
    };
    if (categoryDropdownOpen) {
      document.addEventListener('mousedown', handleClickOutside);
    }
    return () => {
      document.removeEventListener('mousedown', handleClickOutside);
    };
  }, [categoryDropdownOpen]);

  // Synchronize initialFilters if passed from dashboard drill-down
  useEffect(() => {
    if (initialFilters) {
      if (initialFilters.category && initialFilters.category !== 'All') {
        setSelectedCategories([initialFilters.category]);
      } else {
        setSelectedCategories([]);
      }
      setBank(
        initialFilters.bank && initialFilters.bank !== 'All Banks' ? initialFilters.bank : 'All'
      );
      setFinancialYear(initialFilters.financial_year || 'All');
      setDateFrom(initialFilters.date_from || '');
      setDateTo(initialFilters.date_to || '');
      setMonths(initialFilters.months || []);
      if (initialFilters.is_exceptional === true) {
        setOneOffFilter('One-Off');
      } else if (initialFilters.is_exceptional === false) {
        setOneOffFilter('Regular');
      }
      if (initialFilters.is_subscription === true) {
        setSubscriptionFilter('Subscriptions');
      } else if (initialFilters.is_subscription === false) {
        setSubscriptionFilter('Non-Subscriptions');
      }
      setCurrentPage(1);
      setSelectedIds(new Set());
      if (onClearInitialFilters) onClearInitialFilters();
    }
  }, [initialFilters, onClearInitialFilters]);

  const toggleCategory = (cat: string) => {
    setSelectedCategories((prev) =>
      prev.includes(cat) ? prev.filter((c) => c !== cat) : [...prev, cat]
    );
    setCurrentPage(1);
    setSelectedIds(new Set());
  };

  const selectAllCategories = () => {
    const all = Array.from(new Set([...masterCategories, ...selectedCategories]));
    setSelectedCategories(all);
    setCurrentPage(1);
    setSelectedIds(new Set());
  };

  const clearAllCategories = () => {
    setSelectedCategories([]);
    setCurrentPage(1);
    setSelectedIds(new Set());
  };

  const allAvailableCategories = useMemo(() => {
    const set = new Set(masterCategories);
    selectedCategories.forEach((c) => set.add(c));
    return Array.from(set).sort((a, b) => a.localeCompare(b));
  }, [masterCategories, selectedCategories]);

  const filteredCategoriesList = useMemo(() => {
    if (!categorySearchQuery.trim()) return allAvailableCategories;
    const q = categorySearchQuery.toLowerCase();
    return allAvailableCategories.filter((c) => c.toLowerCase().includes(q));
  }, [allAvailableCategories, categorySearchQuery]);

  // Load transactions
  const loadTransactions = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const offset = (currentPage - 1) * pageSize;
      let isExceptionalParam: boolean | undefined = undefined;
      if (oneOffFilter === 'One-Off') isExceptionalParam = true;
      if (oneOffFilter === 'Regular') isExceptionalParam = false;

      let isSubscriptionParam: boolean | undefined = undefined;
      if (subscriptionFilter === 'Subscriptions') isSubscriptionParam = true;
      if (subscriptionFilter === 'Non-Subscriptions') isSubscriptionParam = false;

      const res = await api.getTransactions(scope, {
        search,
        notes,
        bank,
        category: 'All',
        categories: selectedCategories,
        transaction_type: transactionType,
        financial_year: financialYear,
        date_from: dateFrom,
        date_to: dateTo,
        months,
        is_exceptional: isExceptionalParam,
        is_subscription: isSubscriptionParam,
        limit: pageSize,
        offset,
      });
      setRows(res.rows);
      setTotalRows(res.total);
      setSummary(res.summary || null);
    } catch (err: unknown) {
      const msg = err instanceof Error ? err.message : 'Failed to load transactions';
      setError(msg);
    } finally {
      setLoading(false);
    }
  }, [
    scope,
    currentPage,
    pageSize,
    search,
    notes,
    bank,
    selectedCategories,
    transactionType,
    oneOffFilter,
    subscriptionFilter,
    financialYear,
    dateFrom,
    dateTo,
    months,
  ]);

  useEffect(() => {
    loadTransactions();
  }, [loadTransactions]);

  // Reset pagination on filter change
  const handleFilterChange = (setter: (val: string) => void, val: string) => {
    setter(val);
    setCurrentPage(1);
    setSelectedIds(new Set());
  };

  const handleResetFilters = () => {
    setSearch('');
    setNotes('');
    setBank('All');
    setSelectedCategories([]);
    setCategorySearchQuery('');
    setCategoryDropdownOpen(false);
    setTransactionType('Both');
    setOneOffFilter('All');
    setSubscriptionFilter('All');
    setFinancialYear('All');
    setDateFrom('');
    setDateTo('');
    setMonths([]);
    setSelectedPresetName('');
    setCurrentPage(1);
    setSelectedIds(new Set());
  };

  // Load preset
  const handleSelectPreset = (name: string) => {
    setSelectedPresetName(name);
    if (!name || !savedFilters[name]) return;
    const p = savedFilters[name];
    if (p.type !== undefined) setTransactionType(p.type);
    if (p.is_exceptional === true) setOneOffFilter('One-Off');
    else if (p.is_exceptional === false) setOneOffFilter('Regular');
    else setOneOffFilter('All');
    if (p.is_subscription === true) setSubscriptionFilter('Subscriptions');
    else if (p.is_subscription === false) setSubscriptionFilter('Non-Subscriptions');
    else setSubscriptionFilter('All');
    if (p.fy !== undefined) setFinancialYear(p.fy);
    if (p.cats && Array.isArray(p.cats)) {
      setSelectedCategories(p.cats);
      if (p.cats.length > 0) setShowCategoryBreakdown(true);
    } else {
      setSelectedCategories([]);
    }
    if (p.merchant !== undefined) setSearch(p.merchant);
    if (p.notes !== undefined) setNotes(p.notes);
    if (p.bank !== undefined) setBank(p.bank);
    if (p.date_from !== undefined) setDateFrom(p.date_from);
    if (p.date_to !== undefined) setDateTo(p.date_to);
    setMonths([]);
    setCurrentPage(1);
    setSelectedIds(new Set());
  };

  // Save new preset
  const handleSavePreset = async () => {
    if (!newPresetName.trim()) return;
    const updated: Record<string, FilterPreset> = {
      ...savedFilters,
      [newPresetName.trim()]: {
        type: transactionType,
        is_exceptional:
          oneOffFilter === 'One-Off' ? true : oneOffFilter === 'Regular' ? false : undefined,
        is_subscription:
          subscriptionFilter === 'Subscriptions'
            ? true
            : subscriptionFilter === 'Non-Subscriptions'
              ? false
              : undefined,
        fy: financialYear,
        cats: selectedCategories,
        merchant: search,
        notes: notes,
        bank: bank,
        date_from: dateFrom,
        date_to: dateTo,
      },
    };
    try {
      const res = await api.updateFilterPresets(scope, updated);
      onSavedFiltersChange(res.saved_filters);
      setSelectedPresetName(newPresetName.trim());
      setNewPresetName('');
      setShowSavePresetModal(false);
      triggerSaveIndicator('Preset saved');
    } catch (err: unknown) {
      alert(err instanceof Error ? err.message : 'Failed to save preset');
    }
  };

  // Delete preset
  const handleDeletePreset = async () => {
    if (!selectedPresetName || !savedFilters[selectedPresetName]) return;
    if (!window.confirm(`Delete preset "${selectedPresetName}"?`)) return;
    const updated = { ...savedFilters };
    delete updated[selectedPresetName];
    try {
      const res = await api.updateFilterPresets(scope, updated);
      onSavedFiltersChange(res.saved_filters);
      setSelectedPresetName('');
      triggerSaveIndicator('Preset deleted');
    } catch (err: unknown) {
      alert(err instanceof Error ? err.message : 'Failed to delete preset');
    }
  };

  const triggerSaveIndicator = (msg = 'Changes saved') => {
    setSaveStatus(msg);
    setTimeout(() => setSaveStatus(null), 2500);
  };

  // Fingerprints of the rows as currently displayed, so the server can refuse an edit
  // aimed at a row that moved (row ids are positions and shift when a row is deleted).
  const expectsFor = (ids: number[]): Record<string, string> => {
    const out: Record<string, string> = {};
    for (const id of ids) {
      const row = rows.find((r) => r.row_id === id);
      if (row) out[String(id)] = rowFingerprint(row);
    }
    return out;
  };

  // On a stale-data refusal: say so, drop the selection and reload. Returns true if handled.
  const handleStale = (err: unknown): boolean => {
    if (!isStaleRowError(err)) return false;
    alert(
      'These transactions changed since this page loaded (for example on another device). ' +
        'The list has been refreshed - nothing was changed. Please check and try again.'
    );
    setSelectedIds(new Set());
    loadTransactions();
    return true;
  };

  // Inline patch cell
  const handleInlineChange = async (
    rowId: number,
    field: keyof TransactionRow,
    value: string | number | boolean
  ) => {
    const original = rows.find((r) => r.row_id === rowId);

    // Optimistic UI update
    setRows((prev) =>
      prev.map((r) => (r.row_id === rowId ? { ...r, [field]: value } : r))
    );

    try {
      await api.patchTransaction(
        scope,
        rowId,
        { [field]: value },
        original ? rowFingerprint(original) : undefined
      );
      triggerSaveIndicator('Saved');
    } catch (err: unknown) {
      if (handleStale(err)) return;
      const msg = err instanceof Error ? err.message : 'Failed to update transaction';
      setError(msg);
      // Re-sync with backend on error
      loadTransactions();
    }
  };

  // Single delete
  const handleDeleteRow = async (rowId: number, merchant: string) => {
    if (!window.confirm(`Delete transaction for "${merchant}"?`)) return;
    try {
      await api.bulkUpdateTransactions(scope, {
        action: 'delete',
        row_ids: [rowId],
        expects: expectsFor([rowId]),
      });
      setSelectedIds((prev) => {
        const next = new Set(prev);
        next.delete(rowId);
        return next;
      });
      loadTransactions();
      triggerSaveIndicator('Deleted');
    } catch (err: unknown) {
      if (handleStale(err)) return;
      alert(err instanceof Error ? err.message : 'Failed to delete transaction');
    }
  };

  // Bulk actions
  const handleSelectAllCurrentPage = () => {
    if (selectedIds.size === rows.length && rows.length > 0) {
      setSelectedIds(new Set());
      setLastSelectedIndex(null);
    } else {
      setSelectedIds(new Set(rows.map((r) => r.row_id)));
    }
  };

  const handleToggleSelectRow = (
    rowId: number,
    rowIndex: number,
    event?: React.MouseEvent
  ) => {
    const isShift = Boolean(event?.shiftKey) && lastSelectedIndex !== null;

    setSelectedIds((prev) => {
      const next = new Set(prev);
      if (isShift && lastSelectedIndex !== null) {
        const start = Math.min(lastSelectedIndex, rowIndex);
        const end = Math.max(lastSelectedIndex, rowIndex);
        for (let i = start; i <= end; i++) {
          if (rows[i]) {
            next.add(rows[i].row_id);
          }
        }
      } else {
        if (next.has(rowId)) {
          next.delete(rowId);
        } else {
          next.add(rowId);
        }
      }
      return next;
    });

    setLastSelectedIndex(rowIndex);
  };

  const handleApplyBulkCategory = async () => {
    if (!bulkCategory || selectedIds.size === 0) return;
    try {
      await api.bulkUpdateTransactions(scope, {
        action: 'update',
        row_ids: Array.from(selectedIds),
        expects: expectsFor(Array.from(selectedIds)),
        category: bulkCategory,
      });
      triggerSaveIndicator(`Updated category on ${selectedIds.size} rows`);
      setSelectedIds(new Set());
      setBulkCategory('');
      loadTransactions();
    } catch (err: unknown) {
      if (handleStale(err)) return;
      alert(err instanceof Error ? err.message : 'Bulk update failed');
    }
  };

  const handleApplyBulkType = async () => {
    if (!bulkType || selectedIds.size === 0) return;
    try {
      await api.bulkUpdateTransactions(scope, {
        action: 'update',
        row_ids: Array.from(selectedIds),
        expects: expectsFor(Array.from(selectedIds)),
        transaction_type: bulkType,
      });
      triggerSaveIndicator(`Updated type on ${selectedIds.size} rows`);
      setSelectedIds(new Set());
      setBulkType('');
      loadTransactions();
    } catch (err: unknown) {
      if (handleStale(err)) return;
      alert(err instanceof Error ? err.message : 'Bulk update failed');
    }
  };

  const handleApplyBulkSubscription = async (isSub: boolean) => {
    if (selectedIds.size === 0) return;
    try {
      await api.bulkUpdateTransactions(scope, {
        action: 'update',
        row_ids: Array.from(selectedIds),
        expects: expectsFor(Array.from(selectedIds)),
        is_subscription: isSub,
      });
      triggerSaveIndicator(`Updated subscription flag on ${selectedIds.size} rows`);
      setSelectedIds(new Set());
      loadTransactions();
    } catch (err: unknown) {
      if (handleStale(err)) return;
      alert(err instanceof Error ? err.message : 'Bulk update failed');
    }
  };

  const handleApplyBulkOneOff = async (isExceptional: boolean) => {
    if (selectedIds.size === 0) return;
    try {
      await api.bulkUpdateTransactions(scope, {
        action: 'update',
        row_ids: Array.from(selectedIds),
        expects: expectsFor(Array.from(selectedIds)),
        is_exceptional: isExceptional,
      });
      triggerSaveIndicator(
        `Marked ${selectedIds.size} row(s) as ${isExceptional ? 'One-Off' : 'Regular'}`
      );
      setSelectedIds(new Set());
      loadTransactions();
    } catch (err: unknown) {
      if (handleStale(err)) return;
      alert(err instanceof Error ? err.message : 'Bulk update failed');
    }
  };

  const handleApplyBulkDelete = async () => {
    if (selectedIds.size === 0) return;
    if (
      !window.confirm(
        `Are you sure you want to delete ${selectedIds.size} selected transaction(s)? This cannot be undone.`
      )
    )
      return;
    try {
      await api.bulkUpdateTransactions(scope, {
        action: 'delete',
        row_ids: Array.from(selectedIds),
        expects: expectsFor(Array.from(selectedIds)),
      });
      triggerSaveIndicator(`Deleted ${selectedIds.size} rows`);
      setSelectedIds(new Set());
      loadTransactions();
    } catch (err: unknown) {
      if (handleStale(err)) return;
      alert(err instanceof Error ? err.message : 'Bulk delete failed');
    }
  };

  // CSV Export URLs
  const exportUrl = useMemo(() => {
    let isExceptionalParam: boolean | undefined = undefined;
    if (oneOffFilter === 'One-Off') isExceptionalParam = true;
    if (oneOffFilter === 'Regular') isExceptionalParam = false;

    let isSubscriptionParam: boolean | undefined = undefined;
    if (subscriptionFilter === 'Subscriptions') isSubscriptionParam = true;
    if (subscriptionFilter === 'Non-Subscriptions') isSubscriptionParam = false;

    return api.getExportUrl(scope, {
      search,
      notes,
      bank,
      category: 'All',
      categories: selectedCategories,
      transaction_type: transactionType,
      financial_year: financialYear,
      date_from: dateFrom,
      date_to: dateTo,
      months,
      is_exceptional: isExceptionalParam,
      is_subscription: isSubscriptionParam,
    });
  }, [
    scope,
    search,
    notes,
    bank,
    selectedCategories,
    transactionType,
    oneOffFilter,
    subscriptionFilter,
    financialYear,
    dateFrom,
    dateTo,
    months,
  ]);

  const exportSummaryUrl = useMemo(() => {
    let isExceptionalParam: boolean | undefined = undefined;
    if (oneOffFilter === 'One-Off') isExceptionalParam = true;
    if (oneOffFilter === 'Regular') isExceptionalParam = false;

    let isSubscriptionParam: boolean | undefined = undefined;
    if (subscriptionFilter === 'Subscriptions') isSubscriptionParam = true;
    if (subscriptionFilter === 'Non-Subscriptions') isSubscriptionParam = false;

    return api.getExportSummaryUrl(scope, {
      search,
      notes,
      bank,
      category: 'All',
      categories: selectedCategories,
      transaction_type: transactionType,
      financial_year: financialYear,
      date_from: dateFrom,
      date_to: dateTo,
      months,
      is_exceptional: isExceptionalParam,
      is_subscription: isSubscriptionParam,
    });
  }, [
    scope,
    search,
    notes,
    bank,
    selectedCategories,
    transactionType,
    oneOffFilter,
    subscriptionFilter,
    financialYear,
    dateFrom,
    dateTo,
    months,
  ]);

  const exportSheetUrl = useMemo(() => {
    let isExceptionalParam: boolean | undefined = undefined;
    if (oneOffFilter === 'One-Off') isExceptionalParam = true;
    if (oneOffFilter === 'Regular') isExceptionalParam = false;

    let isSubscriptionParam: boolean | undefined = undefined;
    if (subscriptionFilter === 'Subscriptions') isSubscriptionParam = true;
    if (subscriptionFilter === 'Non-Subscriptions') isSubscriptionParam = false;

    return api.getExportSheetUrl(scope, {
      search,
      notes,
      bank,
      category: 'All',
      categories: selectedCategories,
      transaction_type: transactionType,
      financial_year: financialYear,
      date_from: dateFrom,
      date_to: dateTo,
      months,
      is_exceptional: isExceptionalParam,
      is_subscription: isSubscriptionParam,
    });
  }, [
    scope,
    search,
    notes,
    bank,
    selectedCategories,
    transactionType,
    oneOffFilter,
    subscriptionFilter,
    financialYear,
    dateFrom,
    dateTo,
    months,
  ]);

  const totalPages = Math.max(1, Math.ceil(totalRows / pageSize));

  return (
    <div className="space-y-6 pb-24 animate-page-enter">
      {/* Top Header & Save Status */}
      <div className="flex flex-col md:flex-row md:items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold tracking-tight text-[#121a21] dark:text-slate-100 flex items-center gap-3">
            <span>Transactions</span>
            <span className="text-xs px-2.5 py-0.5 rounded-full font-medium bg-cyan-500/10 dark:bg-cyan-900/40 text-cyan-700 dark:text-cyan-300 border border-cyan-500/30 dark:border-cyan-700/50">
              {scope}
            </span>
          </h1>
          <p className="text-xs text-[#485b69] dark:text-slate-400 mt-0.5">
            View, filter, edit, and export your entire ledger with immediate auto-save.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2 sm:gap-3">
          {saveStatus && (
            <div className="flex items-center gap-1.5 px-3 py-1 text-xs font-medium text-emerald-700 dark:text-emerald-400 bg-emerald-500/10 dark:bg-emerald-950/40 border border-emerald-500/30 dark:border-emerald-800/60 rounded-md">
              <CheckCircle2 className="w-3.5 h-3.5" />
              <span>{saveStatus}</span>
            </div>
          )}

          <button
            type="button"
            onClick={() => setShowSheetMapping((v) => !v)}
            title="Map app categories to your Self-Assessment spreadsheet columns"
            className={`flex items-center gap-2 px-3 py-2 text-xs font-medium rounded-lg border shadow-sm transition-colors ${
              showSheetMapping
                ? 'bg-amber-500/15 dark:bg-amber-900/30 text-amber-800 dark:text-amber-200 border-amber-500/40 dark:border-amber-700/60'
                : 'bg-white dark:bg-[#1b262c] hover:bg-[#eef2f5] dark:hover:bg-slate-700/60 text-[#121a21] dark:text-slate-200 border-[#d6dfe5] dark:border-slate-700/50'
            }`}
          >
            <TableProperties className="w-4 h-4 text-amber-600 dark:text-amber-400" />
            <span>Sheet Mapping</span>
            {unmappedFilteredCategories.length > 0 && (
              <span className="px-1.5 py-0.5 text-[10px] font-semibold rounded-full bg-amber-500/20 text-amber-700 dark:text-amber-300 border border-amber-500/40">
                {unmappedFilteredCategories.length} unmapped
              </span>
            )}
          </button>

          <a
            href={exportSheetUrl}
            target="_blank"
            rel="noopener noreferrer"
            title="Download filtered rows laid out to match your Self-Assessment spreadsheet columns"
            className="flex items-center gap-2 px-3 py-2 text-xs font-medium rounded-lg bg-white dark:bg-[#1b262c] hover:bg-[#eef2f5] dark:hover:bg-slate-700/60 text-[#121a21] dark:text-slate-200 border border-[#d6dfe5] dark:border-slate-700/50 shadow-sm transition-colors"
          >
            <FileSpreadsheet className="w-4 h-4 text-amber-600 dark:text-amber-400" />
            <span>Export Sheet CSV</span>
          </a>

          <a
            href={exportSummaryUrl}
            target="_blank"
            rel="noopener noreferrer"
            title="Download per-category totals CSV for Self-Assessment"
            className="flex items-center gap-2 px-3 py-2 text-xs font-medium rounded-lg bg-white dark:bg-[#1b262c] hover:bg-[#eef2f5] dark:hover:bg-slate-700/60 text-[#121a21] dark:text-slate-200 border border-[#d6dfe5] dark:border-slate-700/50 shadow-sm transition-colors"
          >
            <FileSpreadsheet className="w-4 h-4 text-emerald-600 dark:text-emerald-400" />
            <span>Export Summary CSV</span>
          </a>

          <a
            href={exportUrl}
            target="_blank"
            rel="noopener noreferrer"
            className="flex items-center gap-2 px-3 py-2 text-xs font-medium rounded-lg bg-white dark:bg-[#1b262c] hover:bg-[#eef2f5] dark:hover:bg-slate-700/60 text-[#121a21] dark:text-slate-200 border border-[#d6dfe5] dark:border-slate-700/50 shadow-sm transition-colors"
          >
            <Download className="w-4 h-4 text-cyan-600 dark:text-cyan-400" />
            <span>Export CSV</span>
          </a>

          <button
            onClick={loadTransactions}
            disabled={loading}
            className="p-2 rounded-lg bg-white dark:bg-[#1b262c] hover:bg-[#eef2f5] dark:hover:bg-slate-700/60 text-[#485b69] dark:text-slate-300 border border-[#d6dfe5] dark:border-slate-700/50 shadow-sm transition-colors disabled:opacity-50"
            title="Refresh Data"
          >
            <RefreshCw className={`w-4 h-4 ${loading ? 'animate-spin' : ''}`} />
          </button>
        </div>
      </div>

      {/* Self-Assessment Sheet Column Mapping Panel */}
      {showSheetMapping && (
        <div className="bg-white dark:bg-[#1b262c] border border-amber-500/40 dark:border-amber-700/50 rounded-xl p-4 sm:p-5 space-y-4 shadow-sm">
          <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 border-b border-[#d6dfe5] dark:border-slate-700/50 pb-3">
            <div>
              <h2 className="text-sm font-semibold text-[#121a21] dark:text-slate-100 flex items-center gap-2">
                <TableProperties className="w-4 h-4 text-amber-500" />
                <span>Self-Assessment Sheet Column Mapping</span>
                {savingSheetMapping && (
                  <span className="text-[11px] font-normal text-amber-500">Saving...</span>
                )}
              </h2>
              <p className="text-xs text-[#485b69] dark:text-slate-400 mt-0.5">
                Assign each app category to a column in your spreadsheet.{' '}
                <strong>Export Sheet CSV</strong> outputs{' '}
                <code className="text-[11px]">Date, Description, Total</code> followed by these
                columns (refunds subtracted as negative amounts).
              </p>
            </div>
            <div className="flex items-center gap-2 self-start sm:self-center">
              <div className="inline-flex rounded-lg border border-[#d6dfe5] dark:border-slate-700 overflow-hidden text-xs">
                <button
                  type="button"
                  onClick={() => setMappingViewMode('filtered')}
                  className={`px-2.5 py-1.5 font-medium transition-colors ${
                    mappingViewMode === 'filtered'
                      ? 'bg-cyan-600 text-white'
                      : 'bg-[#eef2f5] dark:bg-[#263238] text-[#485b69] dark:text-slate-300 hover:text-[#121a21] dark:hover:text-white'
                  }`}
                >
                  Filtered ({summary?.by_category.length ?? 0})
                </button>
                <button
                  type="button"
                  onClick={() => setMappingViewMode('all')}
                  className={`px-2.5 py-1.5 font-medium transition-colors ${
                    mappingViewMode === 'all'
                      ? 'bg-cyan-600 text-white'
                      : 'bg-[#eef2f5] dark:bg-[#263238] text-[#485b69] dark:text-slate-300 hover:text-[#121a21] dark:hover:text-white'
                  }`}
                >
                  All Categories ({masterCategories.length})
                </button>
              </div>
              <button
                type="button"
                onClick={() => setShowSheetMapping(false)}
                className="p-1.5 rounded-lg text-slate-400 hover:text-slate-200 hover:bg-slate-700/50 transition-colors"
                title="Close mapping panel"
              >
                <X className="w-4 h-4" />
              </button>
            </div>
          </div>

          {unmappedFilteredCategories.length > 0 && (
            <div className="p-3 rounded-lg bg-amber-500/10 dark:bg-amber-950/30 border border-amber-500/30 dark:border-amber-700/50 flex items-start gap-2.5 text-xs text-amber-800 dark:text-amber-200">
              <AlertTriangle className="w-4 h-4 text-amber-500 flex-shrink-0 mt-0.5" />
              <div>
                <span className="font-semibold">
                  {unmappedFilteredCategories.length} filtered{' '}
                  {unmappedFilteredCategories.length === 1 ? 'category is' : 'categories are'}{' '}
                  unmapped:
                </span>{' '}
                {unmappedFilteredCategories.join(', ')}. Their amounts will be placed in a trailing{' '}
                <code className="font-mono font-semibold">Unmapped</code> column so nothing goes
                missing.
              </div>
            </div>
          )}

          {/* Category -> Sheet Column Grid */}
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-2.5 max-h-72 overflow-y-auto pr-1">
            {mappingCategoriesToDisplay.map((cat) => {
              const currentCol = saCategoryMap[cat] || '';
              const isMapped = Boolean(currentCol && saColumnSet.has(currentCol));
              return (
                <div
                  key={cat}
                  className={`flex items-center justify-between gap-2 p-2.5 rounded-lg border text-xs ${
                    isMapped
                      ? 'bg-[#f4f6f8] dark:bg-[#263238]/70 border-[#d6dfe5] dark:border-slate-700/70'
                      : 'bg-amber-500/5 dark:bg-amber-950/20 border-amber-500/30 dark:border-amber-800/50'
                  }`}
                >
                  <span
                    className="font-medium text-[#121a21] dark:text-slate-100 truncate"
                    title={cat}
                  >
                    {cat}
                  </span>
                  <select
                    aria-label={`Map category ${cat} to sheet column`}
                    value={isMapped ? currentCol : ''}
                    onChange={(e) => handleMapCategory(cat, e.target.value)}
                    className="w-44 px-2 py-1 text-xs rounded bg-white dark:bg-[#1b262c] border border-[#d6dfe5] dark:border-slate-600 text-[#121a21] dark:text-slate-200 focus:outline-none focus:border-cyan-500"
                  >
                    <option value="">— Unmapped —</option>
                    {saColumns.map((col) => (
                      <option key={col} value={col}>
                        {col}
                      </option>
                    ))}
                  </select>
                </div>
              );
            })}
          </div>

          {/* Sheet Column Headings Editor */}
          <div className="pt-3 border-t border-[#d6dfe5] dark:border-slate-700/50 space-y-2.5">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <h3 className="text-xs font-semibold text-[#121a21] dark:text-slate-200">
                  Spreadsheet Column Headings ({saColumns.length})
                </h3>
                <p className="text-[11px] text-[#485b69] dark:text-slate-400">
                  Add, remove, or edit headings (e.g.{' '}
                  <code className="font-mono">Vehicle Expenses &gt; Fuel</code>) to match your
                  workbook.
                </p>
              </div>
              <button
                type="button"
                onClick={handleResetSaColumns}
                className="flex items-center gap-1.5 px-2.5 py-1 text-[11px] font-medium rounded bg-[#eef2f5] dark:bg-[#263238] hover:bg-[#e2e8f0] dark:hover:bg-slate-700 text-[#485b69] dark:text-slate-300 border border-[#d6dfe5] dark:border-slate-600 transition-colors"
              >
                <RotateCcw className="w-3 h-3" />
                <span>Reset Defaults</span>
              </button>
            </div>

            <div className="flex flex-wrap gap-1.5">
              {saColumns.map((col) => (
                <span
                  key={col}
                  className="inline-flex items-center gap-1.5 px-2 py-1 rounded-md text-[11px] font-medium bg-[#eef2f5] dark:bg-[#263238] text-[#121a21] dark:text-slate-200 border border-[#d6dfe5] dark:border-slate-700"
                >
                  <span>{col}</span>
                  <button
                    type="button"
                    onClick={() => handleRemoveSaColumn(col)}
                    aria-label={`Remove sheet column ${col}`}
                    className="text-slate-400 hover:text-red-400 transition-colors"
                  >
                    <X className="w-3 h-3" />
                  </button>
                </span>
              ))}
            </div>

            <div className="flex flex-wrap items-center gap-2">
              <input
                type="text"
                value={newSaColumn}
                onChange={(e) => setNewSaColumn(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === 'Enter') {
                    e.preventDefault();
                    handleAddSaColumn();
                  }
                }}
                placeholder="New column heading (e.g. Vehicle Expenses > Tolls)"
                className="flex-1 min-w-[220px] max-w-sm px-2.5 py-1.5 text-xs bg-[#eef2f5] dark:bg-[#263238] border border-[#d6dfe5] dark:border-slate-700 rounded-md text-[#121a21] dark:text-slate-200 focus:outline-none focus:border-cyan-500"
              />
              <button
                type="button"
                onClick={handleAddSaColumn}
                disabled={!newSaColumn.trim()}
                className="flex items-center gap-1.5 px-3 py-1.5 text-xs font-medium rounded-md bg-cyan-600 hover:bg-cyan-500 disabled:opacity-50 text-white transition-colors"
              >
                <Plus className="w-3.5 h-3.5" />
                <span>Add Column</span>
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Filter Toolbar Card */}
      <div className="bg-white dark:bg-[#1b262c] border border-[#d6dfe5] dark:border-slate-700/50 rounded-xl p-4 space-y-4 shadow-sm">
        {/* Preset Selector & Management */}
        <div className="flex flex-wrap items-center justify-between gap-3 pb-3 border-b border-[#d6dfe5] dark:border-slate-700/40">
          <div className="flex items-center gap-2 flex-wrap">
            <Filter className="w-4 h-4 text-cyan-600 dark:text-cyan-400" />
            <span className="text-xs font-medium text-[#485b69] dark:text-slate-300">Filter Presets:</span>
            <select
              value={selectedPresetName}
              onChange={(e) => handleSelectPreset(e.target.value)}
              className="px-2.5 py-1.5 text-xs bg-[#eef2f5] dark:bg-[#263238] border border-[#d6dfe5] dark:border-slate-700 rounded-md text-[#121a21] dark:text-slate-200 focus:outline-none focus:border-cyan-500 transition-colors"
            >
              <option value="">-- Select Saved Preset --</option>
              {Object.keys(savedFilters).map((name) => (
                <option key={name} value={name}>
                  {name}
                </option>
              ))}
            </select>

            {selectedPresetName && (
              <button
                onClick={handleDeletePreset}
                className="p-1.5 text-slate-400 hover:text-red-400 transition-colors"
                title="Delete this preset"
              >
                <Trash2 className="w-3.5 h-3.5" />
              </button>
            )}

            <button
              onClick={() => setShowSavePresetModal(true)}
              className="flex items-center gap-1.5 px-2.5 py-1.5 text-xs font-medium bg-slate-800 hover:bg-slate-700 text-slate-300 rounded-md border border-slate-700 transition-colors"
            >
              <Save className="w-3.5 h-3.5 text-slate-400" />
              <span>Save As Preset</span>
            </button>
          </div>

          <button
            onClick={handleResetFilters}
            className="text-xs text-slate-400 hover:text-cyan-400 transition-colors"
          >
            Reset Filters
          </button>
        </div>

        {/* Filter Inputs Grid */}
        <div className="grid grid-cols-1 sm:grid-cols-2 md:grid-cols-3 lg:grid-cols-5 gap-3">
          {/* Merchant Search */}
          <div className="space-y-1">
            <label className="text-[11px] font-medium text-slate-400">Merchant / Name</label>
            <div className="relative">
              <Search className="w-3.5 h-3.5 text-slate-500 absolute left-2.5 top-1/2 -translate-y-1/2" />
              <input
                type="text"
                placeholder="Search merchant..."
                value={search}
                onChange={(e) => handleFilterChange(setSearch, e.target.value)}
                className="w-full pl-8 pr-2.5 py-1.5 text-xs bg-[#263238] border border-slate-700 rounded-md text-slate-200 placeholder-slate-500 focus:outline-none focus:border-cyan-500"
              />
            </div>
          </div>

          {/* Notes Search */}
          <div className="space-y-1">
            <label className="text-[11px] font-medium text-slate-400">Notes Contains</label>
            <input
              type="text"
              placeholder="Filter notes..."
              value={notes}
              onChange={(e) => handleFilterChange(setNotes, e.target.value)}
              className="w-full px-2.5 py-1.5 text-xs bg-[#263238] border border-slate-700 rounded-md text-slate-200 placeholder-slate-500 focus:outline-none focus:border-cyan-500"
            />
          </div>

          {/* Bank */}
          <div className="space-y-1">
            <label className="text-[11px] font-medium text-slate-400">Bank</label>
            <select
              value={bank}
              onChange={(e) => handleFilterChange(setBank, e.target.value)}
              className="w-full px-2.5 py-1.5 text-xs bg-[#263238] border border-slate-700 rounded-md text-slate-200 focus:outline-none focus:border-cyan-500"
            >
              <option value="All">All Banks</option>
              {masterBanks.map((b) => (
                <option key={b} value={b}>
                  {b}
                </option>
              ))}
            </select>
          </div>

          {/* Category */}
          <div className="space-y-1 relative" ref={categoryDropdownRef}>
            <div className="flex items-center justify-between">
              <label className="text-[11px] font-medium text-slate-400">Category</label>
              {selectedCategories.length > 0 && (
                <button
                  type="button"
                  onClick={clearAllCategories}
                  className="text-[10px] text-cyan-400 hover:text-cyan-300 transition-colors font-medium"
                  title="Reset to All Categories"
                >
                  Clear
                </button>
              )}
            </div>

            <button
              type="button"
              onClick={() => setCategoryDropdownOpen((prev) => !prev)}
              className="w-full px-2.5 py-1.5 text-xs bg-[#263238] border border-slate-700 rounded-md text-slate-200 focus:outline-none focus:border-cyan-500 flex items-center justify-between gap-1.5 text-left transition-colors hover:border-slate-600"
            >
              <span className="truncate">
                {selectedCategories.length === 0 ? (
                  <span className="text-slate-300">All Categories</span>
                ) : selectedCategories.length === 1 ? (
                  <span className="text-slate-100">{selectedCategories[0]}</span>
                ) : (
                  <span className="flex items-center gap-1.5">
                    <span className="text-slate-100">{selectedCategories.length} selected</span>
                    <span className="px-1.5 py-0.2 rounded text-[10px] bg-cyan-900/50 text-cyan-300 border border-cyan-700/50 font-medium">
                      Multi
                    </span>
                  </span>
                )}
              </span>
              <ChevronDown
                className={`w-3.5 h-3.5 text-slate-400 transition-transform flex-shrink-0 ${
                  categoryDropdownOpen ? 'rotate-180 text-cyan-400' : ''
                }`}
              />
            </button>

            {categoryDropdownOpen && (
              <div className="absolute left-0 top-full mt-1 w-64 bg-[#1e293b] border border-slate-700 rounded-lg shadow-2xl z-40 p-2.5 space-y-2">
                {/* Search Box inside dropdown */}
                <div className="relative">
                  <Search className="w-3.5 h-3.5 text-slate-400 absolute left-2.5 top-2.5" />
                  <input
                    type="text"
                    placeholder="Search categories..."
                    value={categorySearchQuery}
                    onChange={(e) => setCategorySearchQuery(e.target.value)}
                    className="w-full pl-8 pr-7 py-1 text-xs bg-[#263238] border border-slate-700 rounded text-slate-200 focus:outline-none focus:border-cyan-500 placeholder-slate-500"
                    autoFocus
                  />
                  {categorySearchQuery && (
                    <button
                      type="button"
                      onClick={() => setCategorySearchQuery('')}
                      className="absolute right-2 top-2 text-slate-400 hover:text-slate-200"
                    >
                      <X className="w-3.5 h-3.5" />
                    </button>
                  )}
                </div>

                {/* Quick Actions */}
                <div className="flex items-center justify-between text-[11px] pt-0.5 border-b border-slate-700/60 pb-1.5">
                  <button
                    type="button"
                    onClick={selectAllCategories}
                    className="text-cyan-400 hover:text-cyan-300 font-medium"
                  >
                    Select All
                  </button>
                  <span className="text-slate-600">|</span>
                  <button
                    type="button"
                    onClick={clearAllCategories}
                    className="text-slate-400 hover:text-slate-200"
                  >
                    Clear (All Categories)
                  </button>
                </div>

                {/* Categories List */}
                <div className="max-h-52 overflow-y-auto space-y-0.5 pr-1 text-xs">
                  {filteredCategoriesList.length === 0 ? (
                    <div className="py-3 text-center text-slate-400 text-xs">No categories match</div>
                  ) : (
                    filteredCategoriesList.map((c) => {
                      const isSelected = selectedCategories.includes(c);
                      return (
                        <label
                          key={c}
                          className={`flex items-center gap-2 px-2 py-1.5 rounded cursor-pointer transition-colors ${
                            isSelected
                              ? 'bg-cyan-950/40 text-cyan-200'
                              : 'hover:bg-slate-800 text-slate-300'
                          }`}
                        >
                          <input
                            type="checkbox"
                            checked={isSelected}
                            onChange={() => toggleCategory(c)}
                            className="w-3.5 h-3.5 rounded border-slate-600 text-cyan-500 focus:ring-0 focus:ring-offset-0 bg-[#263238] cursor-pointer"
                          />
                          <span className="truncate flex-1">{c}</span>
                        </label>
                      );
                    })
                  )}
                </div>
              </div>
            )}
          </div>

          {/* Transaction Type */}
          <div className="space-y-1">
            <label className="text-[11px] font-medium text-slate-400">Type</label>
            <select
              value={transactionType}
              onChange={(e) => handleFilterChange(setTransactionType, e.target.value)}
              className="w-full px-2.5 py-1.5 text-xs bg-[#263238] border border-slate-700 rounded-md text-slate-200 focus:outline-none focus:border-cyan-500"
            >
              <option value="Both">Both (Expenses & Income)</option>
              <option value="Expense">Expense Only</option>
              <option value="Income">Income Only</option>
            </select>
          </div>

          {/* Nature / One-Off */}
          <div className="space-y-1">
            <label className="text-[11px] font-medium text-slate-400">Nature</label>
            <select
              value={oneOffFilter}
              onChange={(e) =>
                handleFilterChange(
                  setOneOffFilter as (v: string) => void,
                  e.target.value
                )
              }
              className="w-full px-2.5 py-1.5 text-xs bg-[#263238] border border-slate-700 rounded-md text-slate-200 focus:outline-none focus:border-cyan-500"
            >
              <option value="All">All Transactions</option>
              <option value="One-Off">One-Offs Only</option>
              <option value="Regular">Regular Living</option>
            </select>
          </div>

          {/* Subscriptions */}
          <div className="space-y-1">
            <label className="text-[11px] font-medium text-slate-400">Subscriptions</label>
            <select
              value={subscriptionFilter}
              onChange={(e) =>
                handleFilterChange(
                  setSubscriptionFilter as (v: string) => void,
                  e.target.value
                )
              }
              className="w-full px-2.5 py-1.5 text-xs bg-[#263238] border border-slate-700 rounded-md text-slate-200 focus:outline-none focus:border-cyan-500"
            >
              <option value="All">All Transactions</option>
              <option value="Subscriptions">Subscriptions Only</option>
              <option value="Non-Subscriptions">Non-Subscriptions</option>
            </select>
          </div>

          {/* Financial Year */}
          <div className="space-y-1">
            <label className="text-[11px] font-medium text-slate-400">Financial Year</label>
            <select
              value={financialYear}
              onChange={(e) => handleFilterChange(setFinancialYear, e.target.value)}
              className="w-full px-2.5 py-1.5 text-xs bg-[#263238] border border-slate-700 rounded-md text-slate-200 focus:outline-none focus:border-cyan-500"
            >
              <option value="All">All Financial Years</option>
              {financialYears.map((fy) => (
                <option key={fy} value={fy}>
                  {fy}
                </option>
              ))}
            </select>
          </div>

          {/* Date Range */}
          <div className="space-y-1 sm:col-span-2 lg:col-span-2">
            <label className="text-[11px] font-medium text-slate-400">Date Range</label>
            <div className="grid grid-cols-2 gap-1.5">
              <input
                type="date"
                value={dateFrom}
                onChange={(e) => {
                  setMonths([]);
                  handleFilterChange(setDateFrom, e.target.value);
                }}
                className="w-full px-2 py-1.5 text-xs bg-[#263238] border border-slate-700 rounded-md text-slate-200 focus:outline-none focus:border-cyan-500"
                title="Date From"
              />
              <input
                type="date"
                value={dateTo}
                onChange={(e) => {
                  setMonths([]);
                  handleFilterChange(setDateTo, e.target.value);
                }}
                className="w-full px-2 py-1.5 text-xs bg-[#263238] border border-slate-700 rounded-md text-slate-200 focus:outline-none focus:border-cyan-500"
                title="Date To"
              />
            </div>
          </div>
        </div>

        {oneOffFilter !== 'All' && (
          <div className="flex items-center justify-between gap-2 pt-2 border-t border-slate-700/40 text-xs text-amber-300">
            <span>
              Filtered to{' '}
              <strong className="font-semibold">
                {oneOffFilter === 'One-Off' ? 'One-Off / Exceptional Spends' : 'Regular Living Spends'}
              </strong>
            </span>
            <button
              type="button"
              onClick={() => {
                setOneOffFilter('All');
                setCurrentPage(1);
              }}
              className="inline-flex items-center gap-1 px-2 py-0.5 rounded bg-slate-800 hover:bg-slate-700 text-slate-300 transition-colors"
            >
              <X className="w-3 h-3" />
              <span>Clear nature filter</span>
            </button>
          </div>
        )}

        {subscriptionFilter !== 'All' && (
          <div className="flex items-center justify-between gap-2 pt-2 border-t border-slate-700/40 text-xs text-amber-300">
            <span>
              Filtered to{' '}
              <strong className="font-semibold">
                {subscriptionFilter === 'Subscriptions'
                  ? 'Subscriptions Only'
                  : 'Non-Subscription Transactions'}
              </strong>
            </span>
            <button
              type="button"
              onClick={() => {
                setSubscriptionFilter('All');
                setCurrentPage(1);
              }}
              className="inline-flex items-center gap-1 px-2 py-0.5 rounded bg-slate-800 hover:bg-slate-700 text-slate-300 transition-colors"
            >
              <X className="w-3 h-3" />
              <span>Clear subscription filter</span>
            </button>
          </div>
        )}

        {selectedCategories.length > 0 && (
          <div className="flex items-center justify-between gap-2 pt-2 border-t border-slate-700/40 text-xs text-cyan-300">
            <span className="truncate">
              Filtered to {selectedCategories.length}{' '}
              {selectedCategories.length === 1 ? 'category' : 'categories'}:{' '}
              <strong className="font-semibold">{selectedCategories.join(', ')}</strong>
            </span>
            <button
              type="button"
              onClick={clearAllCategories}
              className="inline-flex items-center gap-1 px-2 py-0.5 rounded bg-slate-800 hover:bg-slate-700 text-slate-300 transition-colors flex-shrink-0"
              title="Clear category filter"
            >
              <X className="w-3 h-3" />
              <span>Clear category filter</span>
            </button>
          </div>
        )}

        {months.length > 0 && (
          <div className="flex items-center justify-between gap-2 pt-2 border-t border-slate-700/40 text-xs text-cyan-300">
            <span>
              Filtered to selected Dashboard months:{' '}
              <strong className="font-semibold">{months.join(', ')}</strong>
            </span>
            <button
              type="button"
              onClick={() => {
                setMonths([]);
                setCurrentPage(1);
              }}
              className="inline-flex items-center gap-1 px-2 py-0.5 rounded bg-slate-800 hover:bg-slate-700 text-slate-300 transition-colors"
            >
              <X className="w-3 h-3" />
              <span>Clear month filter</span>
            </button>
          </div>
        )}
      </div>

      {/* Filtered Totals & Self-Assessment Category Summary */}
      {summary && totalRows > 0 && (
        <div className="bg-white dark:bg-[#1b262c] border border-[#d6dfe5] dark:border-slate-700/50 rounded-xl p-4 shadow-sm space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="flex flex-wrap items-center gap-4 text-xs">
              <div>
                <div className="text-[11px] text-[#485b69] dark:text-slate-400">
                  Matching Rows
                </div>
                <div className="font-bold text-sm text-[#121a21] dark:text-slate-100 tabular-nums">
                  {totalRows.toLocaleString()}
                </div>
              </div>

              <div className="h-7 w-px bg-[#d6dfe5] dark:bg-slate-700/60" />

              <div>
                <div className="text-[11px] text-[#485b69] dark:text-slate-400">Expenses</div>
                <div className="font-bold text-sm text-[#ff5252] tabular-nums">
                  {formatGBP(summary.expense_total)}
                </div>
              </div>

              <div className="h-7 w-px bg-[#d6dfe5] dark:bg-slate-700/60" />

              <div>
                <div className="text-[11px] text-[#485b69] dark:text-slate-400">
                  Income / Refunds
                </div>
                <div className="font-bold text-sm text-[#2ecc71] tabular-nums">
                  {formatGBP(summary.income_total)}
                </div>
              </div>

              <div className="h-7 w-px bg-[#d6dfe5] dark:bg-slate-700/60" />

              <div>
                <div className="text-[11px] text-[#485b69] dark:text-slate-400">
                  {transactionType === 'Income' ? 'Net Income' : 'Net Spend'}
                </div>
                <div className="font-bold text-sm text-cyan-600 dark:text-cyan-300 tabular-nums">
                  {formatGBP(
                    transactionType === 'Income' ? summary.net_income : summary.net_expense
                  )}
                </div>
              </div>
            </div>

            {summary.by_category.length > 0 && (
              <button
                type="button"
                aria-expanded={showCategoryBreakdown}
                onClick={() => setShowCategoryBreakdown((prev) => !prev)}
                className="inline-flex items-center gap-1.5 px-3 py-1.5 text-xs font-medium rounded-lg bg-[#eef2f5] dark:bg-[#263238] hover:bg-[#e1e7ec] dark:hover:bg-slate-700/60 text-[#121a21] dark:text-slate-200 border border-[#d6dfe5] dark:border-slate-700 transition-colors"
              >
                <span>
                  Category Breakdown ({summary.by_category.length})
                </span>
                {showCategoryBreakdown ? (
                  <ChevronUp className="w-3.5 h-3.5 text-cyan-500" />
                ) : (
                  <ChevronDown className="w-3.5 h-3.5 text-cyan-500" />
                )}
              </button>
            )}
          </div>

          {showCategoryBreakdown && summary.by_category.length > 0 && (
            <div className="border border-[#d6dfe5] dark:border-slate-700/60 rounded-lg overflow-x-auto max-h-64">
              <table className="w-full text-xs text-left">
                <thead className="bg-[#eef2f5] dark:bg-[#263238]/90 text-[11px] uppercase tracking-wider text-[#485b69] dark:text-slate-400 border-b border-[#d6dfe5] dark:border-slate-700/60 sticky top-0">
                  <tr>
                    <th className="py-2 px-3 min-w-[150px]">Category</th>
                    <th className="py-2 px-3 text-right w-24">Transactions</th>
                    <th className="py-2 px-3 text-right w-32">Expenses (£)</th>
                    <th className="py-2 px-3 text-right w-36">Refunds / Income (£)</th>
                    <th className="py-2 px-3 text-right w-32">
                      {transactionType === 'Income' ? 'Net Income (£)' : 'Net Spend (£)'}
                    </th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[#d6dfe5] dark:divide-slate-800/60 font-mono">
                  {summary.by_category.map((item) => (
                    <tr
                      key={item.category}
                      className="hover:bg-[#f4f6f8] dark:hover:bg-slate-800/40 transition-colors"
                    >
                      <td className="py-1.5 px-3 font-sans font-medium text-[#121a21] dark:text-slate-100">
                        {item.category}
                      </td>
                      <td className="py-1.5 px-3 text-right text-[#485b69] dark:text-slate-300 tabular-nums">
                        {item.count}
                      </td>
                      <td className="py-1.5 px-3 text-right text-[#ff5252] tabular-nums">
                        {formatGBP(item.expenses)}
                      </td>
                      <td className="py-1.5 px-3 text-right text-[#2ecc71] tabular-nums">
                        {formatGBP(item.income_or_refunds)}
                      </td>
                      <td className="py-1.5 px-3 text-right font-semibold text-cyan-700 dark:text-cyan-300 tabular-nums">
                        {formatGBP(
                          transactionType === 'Income' ? item.net_income : item.net_expense
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
                <tfoot className="bg-[#eef2f5] dark:bg-[#263238]/90 border-t border-[#d6dfe5] dark:border-slate-700 font-mono text-xs font-bold">
                  <tr>
                    <td className="py-2 px-3 font-sans text-[#121a21] dark:text-slate-100">
                      TOTAL ({summary.by_category.length} categories)
                    </td>
                    <td className="py-2 px-3 text-right text-[#121a21] dark:text-slate-100 tabular-nums">
                      {totalRows}
                    </td>
                    <td className="py-2 px-3 text-right text-[#ff5252] tabular-nums">
                      {formatGBP(summary.expense_total)}
                    </td>
                    <td className="py-2 px-3 text-right text-[#2ecc71] tabular-nums">
                      {formatGBP(summary.income_total)}
                    </td>
                    <td className="py-2 px-3 text-right text-cyan-700 dark:text-cyan-300 tabular-nums">
                      {formatGBP(
                        transactionType === 'Income' ? summary.net_income : summary.net_expense
                      )}
                    </td>
                  </tr>
                </tfoot>
              </table>
            </div>
          )}
        </div>
      )}

      {/* Error Notice */}
      {error && (
        <div className="p-3 bg-red-950/40 border border-red-800/60 rounded-lg flex items-center justify-between gap-2 text-xs text-red-300">
          <div className="flex items-center gap-2">
            <AlertCircle className="w-4 h-4 text-red-400 flex-shrink-0" />
            <span>{error}</span>
          </div>
          <button
            type="button"
            onClick={() => loadTransactions()}
            className="px-2.5 py-1 rounded bg-red-900/60 hover:bg-red-800 text-white font-medium transition-colors"
          >
            Retry
          </button>
        </div>
      )}

      {/* Table & Pagination Card */}
      <div className="bg-[#1b262c] border border-slate-700/50 rounded-lg overflow-hidden flex flex-col">
        {/* Table summary & page size header */}
        <div className="px-4 py-3 border-b border-slate-700/50 flex flex-wrap items-center justify-between gap-3 text-xs text-slate-400">
          <div className="flex items-center gap-2">
            <span>
              Showing{' '}
              <strong className="text-slate-200 font-semibold">
                {totalRows === 0 ? 0 : (currentPage - 1) * pageSize + 1} -{' '}
                {Math.min(currentPage * pageSize, totalRows)}
              </strong>{' '}
              of <strong className="text-slate-200 font-semibold">{totalRows.toLocaleString()}</strong>{' '}
              transactions
            </span>
          </div>

          <div className="flex items-center gap-4">
            <div className="flex items-center gap-1.5">
              <span>Per page:</span>
              <select
                value={pageSize}
                onChange={(e) => {
                  setPageSize(Number(e.target.value));
                  setCurrentPage(1);
                }}
                className="px-2 py-1 bg-[#263238] border border-slate-700 rounded text-slate-200 focus:outline-none"
              >
                <option value={50}>50</option>
                <option value={100}>100</option>
                <option value={200}>200</option>
              </select>
            </div>

            <div className="flex items-center gap-1">
              <button
                onClick={() => setCurrentPage((p) => Math.max(1, p - 1))}
                disabled={currentPage === 1 || loading}
                className="p-1 rounded bg-[#263238] hover:bg-slate-700 text-slate-300 disabled:opacity-40 transition-colors"
                title="Previous page"
              >
                <ChevronLeft className="w-4 h-4" />
              </button>
              <span className="px-2 font-medium text-slate-300">
                {currentPage} / {totalPages}
              </span>
              <button
                onClick={() => setCurrentPage((p) => Math.min(totalPages, p + 1))}
                disabled={currentPage >= totalPages || loading}
                className="p-1 rounded bg-[#263238] hover:bg-slate-700 text-slate-300 disabled:opacity-40 transition-colors"
                title="Next page"
              >
                <ChevronRight className="w-4 h-4" />
              </button>
            </div>
          </div>
        </div>

        {/* Responsive Table */}
        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs text-slate-300">
            <thead className="bg-[#263238]/80 text-[11px] uppercase tracking-wider text-slate-400 border-b border-slate-700/60 sticky top-0">
              <tr>
                <th className="py-2.5 px-3 w-8 text-center">
                  <input
                    type="checkbox"
                    checked={rows.length > 0 && selectedIds.size === rows.length}
                    onChange={handleSelectAllCurrentPage}
                    className="rounded border-slate-600 bg-slate-800 text-cyan-600 focus:ring-0 cursor-pointer"
                  />
                </th>
                <th className="py-2.5 px-3 w-28 min-w-[110px] whitespace-nowrap">Date</th>
                <th className="py-2.5 px-3 min-w-[180px]">Merchant / Name</th>
                <th className="py-2.5 px-3 w-24 text-right">Amount (£)</th>
                <th className="py-2.5 px-3 w-24">Type</th>
                <th className="py-2.5 px-3 w-28">Bank</th>
                <th className="py-2.5 px-3 min-w-[150px]">Category</th>
                <th className="py-2.5 px-3 min-w-[160px]">Notes</th>
                <th className="py-2.5 px-3 w-16 text-center">Sub?</th>
                <th className="py-2.5 px-3 w-20 text-center">One-Off?</th>
                <th className="py-2.5 px-3 w-12 text-center">Action</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-800/60 font-mono">
              {rows.length === 0 ? (
                <tr>
                  <td colSpan={11} className="py-12 text-center text-slate-500 font-sans text-xs">
                    {loading ? 'Loading transactions...' : 'No transactions match current filters.'}
                  </td>
                </tr>
              ) : (
                rows.map((row, idx) => {
                  const isSelected = selectedIds.has(row.row_id);
                  const isIncome = row.Transaction_Type === 'Income';

                  return (
                    <tr
                      key={row.row_id}
                      className={`hover:bg-slate-800/40 transition-colors ${
                        isSelected ? 'bg-cyan-950/20' : ''
                      }`}
                    >
                      {/* Checkbox */}
                      <td className="py-2 px-3 text-center">
                        <input
                          type="checkbox"
                          checked={isSelected}
                          onClick={(e) => handleToggleSelectRow(row.row_id, idx, e)}
                          onChange={() => {}}
                          className="rounded border-slate-600 bg-slate-800 text-cyan-600 focus:ring-0 cursor-pointer"
                        />
                      </td>

                      {/* Date */}
                      <td className="py-2 px-3 min-w-[110px] whitespace-nowrap">
                        <input
                          type="text"
                          defaultValue={row.Date}
                          onBlur={(e) => {
                            if (e.target.value !== row.Date) {
                              handleInlineChange(row.row_id, 'Date', e.target.value);
                            }
                          }}
                          className="w-full min-w-[95px] bg-transparent border-b border-transparent hover:border-slate-600 focus:border-cyan-500 px-1 py-0.5 text-xs text-slate-300 font-mono focus:bg-[#263238] rounded-sm outline-none"
                        />
                      </td>

                      {/* Name / Merchant */}
                      <td className="py-2 px-3">
                        <input
                          type="text"
                          defaultValue={row.Name}
                          onBlur={(e) => {
                            if (e.target.value !== row.Name) {
                              handleInlineChange(row.row_id, 'Name', e.target.value);
                            }
                          }}
                          className="w-full bg-transparent border-b border-transparent hover:border-slate-600 focus:border-cyan-500 px-1 py-0.5 text-xs text-slate-200 font-sans focus:bg-[#263238] rounded-sm outline-none"
                        />
                      </td>

                      {/* Amount */}
                      <td className="py-2 px-3 text-right">
                        <input
                          type="number"
                          step="0.01"
                          defaultValue={row.Amount}
                          onBlur={(e) => {
                            const val = parseFloat(e.target.value);
                            if (!isNaN(val) && val !== row.Amount) {
                              handleInlineChange(row.row_id, 'Amount', val);
                            }
                          }}
                          className={`w-full text-right bg-transparent border-b border-transparent hover:border-slate-600 focus:border-cyan-500 px-1 py-0.5 text-xs font-mono font-medium focus:bg-[#263238] rounded-sm outline-none ${
                            isIncome ? 'text-emerald-400' : 'text-slate-200'
                          }`}
                        />
                      </td>

                      {/* Type */}
                      <td className="py-2 px-3 font-sans">
                        <select
                          value={row.Transaction_Type}
                          onChange={(e) =>
                            handleInlineChange(row.row_id, 'Transaction_Type', e.target.value)
                          }
                          className={`bg-transparent border-b border-transparent hover:border-slate-600 focus:border-cyan-500 px-1 py-0.5 text-xs rounded-sm outline-none cursor-pointer ${
                            isIncome ? 'text-emerald-400 font-medium' : 'text-slate-300'
                          }`}
                        >
                          <option value="Expense" className="bg-[#1b262c] text-slate-200">
                            Expense
                          </option>
                          <option value="Income" className="bg-[#1b262c] text-emerald-400">
                            Income
                          </option>
                        </select>
                      </td>

                      {/* Bank */}
                      <td className="py-2 px-3 font-sans">
                        <select
                          value={row.Bank}
                          onChange={(e) =>
                            handleInlineChange(row.row_id, 'Bank', e.target.value)
                          }
                          className="bg-transparent border-b border-transparent hover:border-slate-600 focus:border-cyan-500 px-1 py-0.5 text-xs text-slate-300 rounded-sm outline-none cursor-pointer"
                        >
                          {masterBanks.map((b) => (
                            <option key={b} value={b} className="bg-[#1b262c] text-slate-200">
                              {b}
                            </option>
                          ))}
                        </select>
                      </td>

                      {/* Category */}
                      <td className="py-2 px-3 font-sans">
                        <select
                          value={row.Category}
                          onChange={(e) =>
                            handleInlineChange(row.row_id, 'Category', e.target.value)
                          }
                          className="w-full bg-transparent border-b border-transparent hover:border-slate-600 focus:border-cyan-500 px-1 py-0.5 text-xs text-cyan-300 rounded-sm outline-none cursor-pointer"
                        >
                          {masterCategories.map((c) => (
                            <option key={c} value={c} className="bg-[#1b262c] text-slate-200">
                              {c}
                            </option>
                          ))}
                        </select>
                      </td>

                      {/* Notes */}
                      <td className="py-2 px-3">
                        <input
                          type="text"
                          defaultValue={row.Notes}
                          placeholder="Add notes..."
                          onBlur={(e) => {
                            if (e.target.value !== row.Notes) {
                              handleInlineChange(row.row_id, 'Notes', e.target.value);
                            }
                          }}
                          className="w-full bg-transparent border-b border-transparent hover:border-slate-600 focus:border-cyan-500 px-1 py-0.5 text-xs text-slate-400 font-sans focus:bg-[#263238] rounded-sm outline-none"
                        />
                      </td>

                      {/* Subscription */}
                      <td className="py-2 px-3 text-center">
                        <input
                          type="checkbox"
                          checked={row.Is_Subscription}
                          onChange={(e) =>
                            handleInlineChange(row.row_id, 'Is_Subscription', e.target.checked)
                          }
                          className="rounded border-slate-600 bg-slate-800 text-amber-500 focus:ring-0 cursor-pointer"
                          title="Subscription flag"
                        />
                      </td>

                      {/* One-Off / Exceptional */}
                      <td className="py-2 px-3 text-center">
                        <button
                          type="button"
                          onClick={() =>
                            handleInlineChange(row.row_id, 'Is_Exceptional', !row.Is_Exceptional)
                          }
                          className={`inline-flex items-center px-1.5 py-0.5 rounded text-[10px] font-medium transition-all ${
                            row.Is_Exceptional
                              ? 'bg-amber-500/20 text-amber-300 border border-amber-500/40 hover:bg-amber-500/30'
                              : 'bg-slate-800/60 text-slate-500 border border-slate-700/60 hover:text-slate-300'
                          }`}
                          title={
                            row.Is_Exceptional
                              ? 'Marked as One-Off (Excluded from regular monthly baseline)'
                              : 'Click to tag as One-Off spend'
                          }
                        >
                          {row.Is_Exceptional ? 'One-Off' : 'Regular'}
                        </button>
                      </td>

                      {/* Single Action */}
                      <td className="py-2 px-3 text-center">
                        <button
                          onClick={() => handleDeleteRow(row.row_id, row.Name)}
                          className="p-1 text-slate-500 hover:text-red-400 transition-colors"
                          title="Delete row"
                        >
                          <Trash2 className="w-3.5 h-3.5" />
                        </button>
                      </td>
                    </tr>
                  );
                })
              )}
            </tbody>
          </table>
        </div>
      </div>

      {/* Floating Bulk Action Bar (when rows are selected) */}
      {selectedIds.size > 0 && (
        <div className="fixed bottom-6 left-1/2 -translate-x-1/2 z-40 bg-[#1b262c]/95 backdrop-blur border border-cyan-500/40 rounded-xl px-5 py-3 shadow-2xl flex flex-wrap items-center gap-4 text-xs">
          <div className="flex items-center gap-2">
            <span className="px-2.5 py-1 bg-cyan-900/60 text-cyan-300 font-semibold rounded-full border border-cyan-700/60">
              {selectedIds.size} selected
            </span>
          </div>

          <div className="h-4 w-px bg-slate-700 hidden sm:block" />

          {/* Bulk Category */}
          <div className="flex items-center gap-1.5">
            <Tag className="w-3.5 h-3.5 text-slate-400" />
            <select
              value={bulkCategory}
              onChange={(e) => setBulkCategory(e.target.value)}
              className="px-2 py-1 bg-[#263238] border border-slate-700 rounded text-slate-200 focus:outline-none"
            >
              <option value="">Set Category...</option>
              {masterCategories.map((c) => (
                <option key={c} value={c}>
                  {c}
                </option>
              ))}
            </select>
            <button
              onClick={handleApplyBulkCategory}
              disabled={!bulkCategory}
              className="px-2.5 py-1 bg-cyan-600 hover:bg-cyan-500 text-white rounded font-medium disabled:opacity-40 transition-colors"
            >
              Apply
            </button>
          </div>

          <div className="h-4 w-px bg-slate-700 hidden sm:block" />

          {/* Bulk Type */}
          <div className="flex items-center gap-1.5">
            <select
              value={bulkType}
              onChange={(e) => setBulkType(e.target.value)}
              className="px-2 py-1 bg-[#263238] border border-slate-700 rounded text-slate-200 focus:outline-none"
            >
              <option value="">Set Type...</option>
              <option value="Expense">Expense</option>
              <option value="Income">Income</option>
            </select>
            <button
              onClick={handleApplyBulkType}
              disabled={!bulkType}
              className="px-2.5 py-1 bg-cyan-600 hover:bg-cyan-500 text-white rounded font-medium disabled:opacity-40 transition-colors"
            >
              Apply
            </button>
          </div>

          <div className="h-4 w-px bg-slate-700 hidden sm:block" />

          {/* Bulk Subscription */}
          <div className="flex items-center gap-1">
            <Repeat className="w-3.5 h-3.5 text-slate-400" />
            <button
              onClick={() => handleApplyBulkSubscription(true)}
              className="px-2 py-1 bg-slate-800 hover:bg-slate-700 text-amber-300 rounded font-medium transition-colors"
              title="Flag selected as subscriptions"
            >
              + Sub
            </button>
            <button
              onClick={() => handleApplyBulkSubscription(false)}
              className="px-2 py-1 bg-slate-800 hover:bg-slate-700 text-slate-300 rounded font-medium transition-colors"
              title="Remove subscription flag"
            >
              - Sub
            </button>
          </div>

          <div className="h-4 w-px bg-slate-700 hidden sm:block" />

          {/* Bulk One-Off */}
          <div className="flex items-center gap-1">
            <button
              onClick={() => handleApplyBulkOneOff(true)}
              className="px-2 py-1 bg-amber-950/50 hover:bg-amber-900/60 text-amber-300 border border-amber-700/50 rounded font-medium transition-colors"
              title="Flag selected as One-Off / Exceptional"
            >
              + One-Off
            </button>
            <button
              onClick={() => handleApplyBulkOneOff(false)}
              className="px-2 py-1 bg-slate-800 hover:bg-slate-700 text-slate-300 rounded font-medium transition-colors"
              title="Mark selected as Regular spend"
            >
              - One-Off
            </button>
          </div>

          <div className="h-4 w-px bg-slate-700 hidden sm:block" />

          {/* Bulk Delete */}
          <button
            onClick={handleApplyBulkDelete}
            className="flex items-center gap-1 px-3 py-1 bg-red-950/80 hover:bg-red-900 text-red-200 border border-red-800/80 rounded font-medium transition-colors"
          >
            <Trash2 className="w-3.5 h-3.5" />
            <span>Delete</span>
          </button>

          {/* Clear Selection */}
          <button
            onClick={() => setSelectedIds(new Set())}
            className="p-1 text-slate-400 hover:text-slate-200 transition-colors ml-1"
            title="Deselect all"
          >
            <X className="w-4 h-4" />
          </button>
        </div>
      )}

      {/* Save Preset Modal */}
      {showSavePresetModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-black/60 backdrop-blur-sm">
          <div className="bg-[#1b262c] border border-slate-700 rounded-xl p-5 w-full max-w-sm space-y-4 shadow-2xl">
            <div className="flex items-center justify-between">
              <h3 className="text-sm font-semibold text-slate-100 flex items-center gap-2">
                <Save className="w-4 h-4 text-cyan-400" />
                <span>Save Current Filters</span>
              </h3>
              <button
                onClick={() => setShowSavePresetModal(false)}
                className="text-slate-400 hover:text-slate-200"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            <p className="text-xs text-slate-400">
              Provide a name to save your current search, bank, category, and date parameters.
            </p>

            <input
              type="text"
              placeholder="e.g. Groceries 2025-2026"
              value={newPresetName}
              onChange={(e) => setNewPresetName(e.target.value)}
              className="w-full px-3 py-2 text-xs bg-[#263238] border border-slate-700 rounded-md text-slate-200 focus:outline-none focus:border-cyan-500"
              autoFocus
            />

            <div className="flex justify-end gap-2 pt-2">
              <button
                onClick={() => setShowSavePresetModal(false)}
                className="px-3 py-1.5 text-xs text-slate-400 hover:text-slate-200"
              >
                Cancel
              </button>
              <button
                onClick={handleSavePreset}
                disabled={!newPresetName.trim()}
                className="px-3.5 py-1.5 text-xs font-medium bg-cyan-600 hover:bg-cyan-500 text-white rounded-md disabled:opacity-40 transition-colors"
              >
                Save Preset
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
};
