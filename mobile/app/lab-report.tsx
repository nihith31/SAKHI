import React, { useState, useEffect } from 'react';
import {
  StyleSheet, Text, View, ScrollView, TouchableOpacity,
  ActivityIndicator, Alert, FlatList, Modal, TextInput,
  RefreshControl
} from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';
import { LinearGradient } from 'expo-linear-gradient';
import * as DocumentPicker from 'expo-document-picker';
import { useTranslation } from 'react-i18next';
import { useTheme } from '../services/themeContext';
import { supabase } from '../services/supabase';
import axios from 'axios';
import { useRouter } from 'expo-router';
import { Ionicons } from '@expo/vector-icons';

const API_URL = process.env.EXPO_PUBLIC_API_URL || 'https://sakhiai.up.railway.app';

interface LabReport {
  id: string;
  file_url: string;
  signed_url?: string | null; // short-lived link to the (private) file; expires in 1 hour
  report_date: string;
  ai_analysis: string | null;
  extracted_values: any | null;
  language: string;
  created_at: string;
}

export default function LabReportScreen() {
  const { t } = useTranslation();
  const router = useRouter();
  const { colors, isDark } = useTheme();
  const styles = getStyles(colors, isDark);

  const [uploading, setUploading] = useState(false);
  const [reports, setReports] = useState<LabReport[]>([]);
  const [loadingReports, setLoadingReports] = useState(false);
  const [refreshing, setRefreshing] = useState(false);
  const [selectedReport, setSelectedReport] = useState<LabReport | null>(null);
  const [showManualModal, setShowManualModal] = useState(false);
  const [manualReportId, setManualReportId] = useState<string | null>(null);
  const [manualEntries, setManualEntries] = useState<Record<string, { value: string; unit: string }>>({});
  const [savingManual, setSavingManual] = useState(false);

  const VITAL_MARKERS = ['LH', 'FSH', 'AMH', 'Testosterone', 'TSH', 'Insulin'];

  const getMissingMarkers = (extractedValues: Record<string, any>) => {
    const found = Object.entries(extractedValues)
      .filter(([_, info]) => {
        const val = String(info.value || '').toLowerCase().trim();
        const status = String(info.status || '').toLowerCase().trim();
        return val !== '' && val !== 'not-found' && val !== 'not found' && status !== 'not-found' && status !== 'not found';
      })
      .map(([k, _]) => k.toLowerCase());
    return VITAL_MARKERS.filter(m => !found.includes(m.toLowerCase()));
  };

  const DEFAULT_UNITS: Record<string, string> = {
    LH: 'mIU/mL',
    FSH: 'mIU/mL',
    AMH: 'ng/mL',
    Testosterone: 'ng/dL',
    TSH: 'uIU/mL',
    Insulin: 'uIU/mL',
  };

  const openManualEntryModal = (reportId: string, missing: string[]) => {
    const entries: Record<string, { value: string; unit: string }> = {};
    missing.forEach(m => { 
      entries[m] = { value: '', unit: DEFAULT_UNITS[m] || '' }; 
    });
    setManualEntries(entries);
    setManualReportId(reportId);
    setShowManualModal(true);
  };

  const handleSaveManualEntries = async () => {
    if (!manualReportId) return;
    const filled = Object.entries(manualEntries)
      .filter(([_, v]) => v.value.trim())
      .map(([hormone, v]) => ({ hormone, value: v.value, unit: v.unit || '' }));
    if (filled.length === 0) { setShowManualModal(false); return; }
    setSavingManual(true);
    try {
      const headers = await getHeaders();
      await axios.patch(`${API_URL}/api/lab-reports/update-values/${manualReportId}`, { entries: filled }, { headers });
      setShowManualModal(false);
      fetchReports();
    } catch (err) {
      Alert.alert(t('Error', 'Error'), t('ManualSaveFailed', 'Failed to save values.'));
    } finally {
      setSavingManual(false);
    }
  };

  useEffect(() => {
    fetchReports();
  }, []);

  const getHeaders = async () => {
    const { data: { session } } = await supabase.auth.getSession();
    return {
      Authorization: `Bearer ${session?.access_token || ''}`,
    };
  };

  const fetchReports = async (silent = false) => {
    if (!silent) setLoadingReports(true);
    try {
      const headers = await getHeaders();
      const res = await axios.get(`${API_URL}/api/lab-reports`, { headers });
      setReports(res.data.reports || []);
    } catch (err) {
      console.log('Error fetching reports:', err);
    } finally {
      if (!silent) setLoadingReports(false);
    }
  };

  const onRefresh = async () => {
    setRefreshing(true);
    await fetchReports(true);
    setRefreshing(false);
  };

  const handlePickAndUpload = async () => {
    try {
      const result = await DocumentPicker.getDocumentAsync({
        type: ['application/pdf', 'image/jpeg', 'image/png', 'image/jpg'],
        copyToCacheDirectory: true,
      });

      if (result.canceled || !result.assets || result.assets.length === 0) return;

      const file = result.assets[0];
      setUploading(true);

      const formData = new FormData();
      formData.append('file', {
        uri: file.uri,
        name: file.name,
        type: file.mimeType || 'application/pdf',
      } as any);

      const { data: { session } } = await supabase.auth.getSession();
      const response = await fetch(`${API_URL}/api/lab-reports/upload`, {
        method: 'POST',
        body: formData,
        headers: {
          'Authorization': `Bearer ${session?.access_token || ''}`,
          'Accept': 'application/json',
        },
      });

      if (!response.ok) {
        const errorText = await response.text();
        throw new Error(`Server returned status ${response.status}: ${errorText}`);
      }

      Alert.alert(
        t('LabUploadSuccess', 'Uploaded! 🧪'),
        t('LabUploadMessage', 'Your lab report is uploaded. AI analysis is running in the background — check back in a moment.')
      );

      // Poll for analysis after a delay
      setTimeout(() => fetchReports(), 8000);
    } catch (err: any) {
      console.error('Upload error:', err);
      Alert.alert(t('Error', 'Error'), t('LabUploadFailed', 'Failed to upload lab report. Make sure the server is running.'));
    } finally {
      setUploading(false);
    }
  };

  const handleRefreshReport = async (reportId: string) => {
    try {
      const headers = await getHeaders();
      await axios.post(`${API_URL}/api/lab-reports/analyze/${reportId}`, {}, { headers });
      Alert.alert(t('LabReanalyzed', 'Re-analysis Started'), t('LabReanalyzedMsg', 'AI is re-analyzing your report. Pull to refresh in a moment.'));
      setTimeout(() => fetchReports(true), 8000);
    } catch (err) {
      console.error('Reanalyze error:', err);
      Alert.alert(t('Error', 'Error'), t('ReanalyzeFailed', 'Failed to re-run analysis.'));
    }
  };

  const handleDeleteReport = async (reportId: string) => {
    Alert.alert(
      t('DeleteReport', 'Delete Report 🗑️'),
      t('DeleteReportConfirm', 'Are you sure you want to delete this lab report? This cannot be undone.'),
      [
        { text: 'Cancel', style: 'cancel' },
        {
          text: 'Delete',
          style: 'destructive',
          onPress: async () => {
            try {
              const headers = await getHeaders();
              await axios.delete(`${API_URL}/api/lab-reports/${reportId}`, { headers });
              setSelectedReport(null);
              fetchReports(true);
              Alert.alert(t('Success', 'Success'), t('ReportDeleted', 'Lab report deleted.'));
            } catch (err) {
              console.error('Delete error:', err);
              Alert.alert(t('Error', 'Error'), t('DeleteFailed', 'Failed to delete report.'));
            }
          }
        }
      ]
    );
  };

  const getStatusColor = (status: string) => {
    switch (status) {
      case 'normal': return colors.secondary || '#8FAB96';
      case 'mildly_abnormal': return '#F5A623';
      case 'significantly_abnormal': return colors.primary || '#E67E80';
      case 'manual_entry': return '#5B8DEF';
      default: return colors.textLight;
    }
  };

  const getStatusLabel = (status: string) => {
    switch (status) {
      case 'normal': return t('Normal', 'Normal ✅');
      case 'mildly_abnormal': return t('MildlyAbnormal', 'Mildly Abnormal ⚠️');
      case 'significantly_abnormal': return t('SignificantlyAbnormal', 'Abnormal 🚨');
      case 'manual_entry': return t('ManualEntry', 'Manual ✏️');
      default: return status;
    }
  };

  const formatDateTime = (dateStr: string) => {
    try {
      const d = new Date(dateStr);
      const date = d.toLocaleDateString();
      const time = d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
      return `${date} at ${time}`;
    } catch (e) {
      return dateStr;
    }
  };

  const renderReportCard = (report: LabReport) => {
    const isSelected = selectedReport?.id === report.id;
    const hasAnalysis = !!report.ai_analysis;
    const extractedValues = report.extracted_values?.extracted_values || {};
    const keyFindings: string[] = report.extracted_values?.key_findings || [];
    const suggestions: string[] = report.extracted_values?.suggested_followup || [];

    return (
      <TouchableOpacity
        key={report.id}
        style={[styles.reportCard, isSelected && styles.reportCardSelected]}
        onPress={() => setSelectedReport(isSelected ? null : report)}
        activeOpacity={0.8}
      >
        {/* Header Row */}
        <View style={styles.reportCardHeader}>
          <View style={styles.reportCardIcon}>
            <Text style={styles.reportIconText}>🧪</Text>
          </View>
          <View style={styles.reportCardMeta}>
            <Text style={styles.reportCardTitle} numberOfLines={1}>
              {t('LabReport', 'Lab Report')} — {report.report_date}
            </Text>
            <Text style={styles.reportCardDate}>
              {t('UploadedOn', 'Uploaded')} {formatDateTime(report.created_at)}
            </Text>
          </View>
          <View style={styles.headerActions}>
            <View style={[styles.analysisStatusBadge, { backgroundColor: hasAnalysis ? colors.secondaryLight : colors.primaryLight, marginRight: 8 }]}>
              <Text style={[styles.analysisStatusText, { color: hasAnalysis ? colors.secondary : colors.primary }]}>
                {hasAnalysis ? t('Analyzed', 'Analyzed') : t('Pending', 'Pending...')}
              </Text>
            </View>
            <TouchableOpacity
              style={styles.headerDeleteBtn}
              onPress={() => handleDeleteReport(report.id)}
              activeOpacity={0.7}
            >
              <Ionicons name="trash-outline" size={18} color={colors.error || '#E67E80'} />
            </TouchableOpacity>
          </View>
        </View>

        {/* Expanded Analysis View */}
        {isSelected && (
          <View style={styles.analysisContainer}>
            {/* Hormone Values Table */}
            {(() => {
              const validValues = Object.entries(extractedValues).filter(([_, info]: [string, any]) => {
                const val = String(info.value || '').toLowerCase().trim();
                const status = String(info.status || '').toLowerCase().trim();
                return val !== '' && val !== 'not-found' && val !== 'not found' && status !== 'not-found' && status !== 'not found';
              });
              if (validValues.length === 0) return null;
              return (
                <View style={styles.valuesSection}>
                  <Text style={styles.sectionHeading}>{t('HormoneValues', 'Extracted Hormone Values')}</Text>
                  {validValues.map(([hormone, info]: [string, any]) => (
                    <View key={hormone} style={styles.hormoneRow}>
                      <View style={styles.hormoneNameContainer}>
                        <Text style={styles.hormoneName}>{hormone}</Text>
                        <Text style={styles.hormoneValue}>{info.value} {info.unit}</Text>
                      </View>
                      <View style={[styles.statusBadge, { backgroundColor: getStatusColor(info.status) + '22' }]}>
                        <Text style={[styles.statusBadgeText, { color: getStatusColor(info.status) }]}>
                          {getStatusLabel(info.status)}
                        </Text>
                      </View>
                    </View>
                  ))}
                </View>
              );
            })()}

            {/* Missing Markers Verification Banner */}
            {hasAnalysis && (() => {
              const missing = getMissingMarkers(extractedValues);
              if (missing.length === 0) return null;
              return (
                <TouchableOpacity
                  style={[styles.findingsSection, { backgroundColor: isDark ? '#2D2A1E' : '#FFFBE6', borderWidth: 1, borderColor: '#F5A623' }]}
                  onPress={() => openManualEntryModal(report.id, missing)}
                  activeOpacity={0.7}
                >
                  <Text style={[styles.sectionHeading, { color: '#F5A623' }]}>⚠️ {missing.length} Vital Marker{missing.length > 1 ? 's' : ''} Missing</Text>
                  <Text style={{ fontSize: 13, color: colors.textMedium, lineHeight: 19 }}>
                    {missing.join(', ')} — Tap here to enter values manually from your report.
                  </Text>
                </TouchableOpacity>
              );
            })()}

            {/* AI Summary */}
            {report.ai_analysis ? (
              <View style={styles.summarySection}>
                <Text style={styles.sectionHeading}>{t('AISummary', 'Sakhi AI Summary')}</Text>
                <Text style={styles.summaryText}>{report.ai_analysis}</Text>
              </View>
            ) : (
              <View style={styles.pendingContainer}>
                <ActivityIndicator color={colors.primary} />
                <Text style={styles.pendingText}>{t('AnalysisPending', 'AI analysis in progress... Pull to refresh.')}</Text>
              </View>
            )}

            {/* Key Findings */}
            {keyFindings.length > 0 && (
              <View style={styles.findingsSection}>
                <Text style={styles.sectionHeading}>{t('KeyFindings', 'Key Findings')}</Text>
                {keyFindings.map((finding, i) => (
                  <View key={i} style={styles.listRow}>
                    <Text style={[styles.listBullet, { color: colors.primary }]}>•</Text>
                    <Text style={styles.listText}>{finding}</Text>
                  </View>
                ))}
              </View>
            )}

            {/* Suggested Follow-up */}
            {suggestions.length > 0 && (
              <View style={[styles.findingsSection, { backgroundColor: colors.secondaryLight }]}>
                <Text style={[styles.sectionHeading, { color: colors.textDark }]}>{t('SuggestedFollowup', 'Suggested Next Steps')}</Text>
                {suggestions.map((s, i) => (
                  <View key={i} style={styles.listRow}>
                    <Text style={[styles.listBullet, { color: colors.secondary }]}>💡</Text>
                    <Text style={[styles.listText, { color: colors.textMedium }]}>{s}</Text>
                  </View>
                ))}
              </View>
            )}

            {/* Disclaimer */}
            <Text style={styles.disclaimer}>
              {t('LabDisclaimer', '⚠️ This is an AI-assisted interpretation for informational purposes only and is NOT a medical diagnosis. Please consult your doctor for professional advice.')}
            </Text>

            {/* Re-analyze button */}
            <TouchableOpacity
              style={styles.reanalyzeBtn}
              onPress={() => handleRefreshReport(report.id)}
            >
              <Text style={styles.reanalyzeBtnText}>{t('Reanalyze', 'Re-analyze with AI 🔄')}</Text>
            </TouchableOpacity>

        {/* Manual Entry Modal */}
        <Modal visible={showManualModal} transparent animationType="slide">
          <View style={styles.modalOverlay}>
            <View style={[styles.modalContent, { backgroundColor: colors.card }]}>
              <Text style={[styles.sectionHeading, { marginBottom: 12 }]}>📝 Enter Missing Values</Text>
              <ScrollView style={{ maxHeight: 320 }}>
                {Object.entries(manualEntries).map(([hormone, entry]) => (
                  <View key={hormone} style={{ marginBottom: 12 }}>
                    <Text style={{ fontSize: 14, fontWeight: '600', color: colors.textDark, marginBottom: 4 }}>{hormone}</Text>
                    <View style={{ flexDirection: 'row', gap: 8 }}>
                      <TextInput
                        style={[styles.manualInput, { flex: 2, borderColor: colors.border, color: colors.textDark }]}
                        placeholder="Value"
                        placeholderTextColor={colors.textLight}
                        keyboardType="decimal-pad"
                        value={entry.value}
                        onChangeText={(v) => setManualEntries(prev => ({ ...prev, [hormone]: { ...prev[hormone], value: v } }))}
                      />
                      <TextInput
                        style={[styles.manualInput, { flex: 1, borderColor: colors.border, color: colors.textDark }]}
                        placeholder="Unit"
                        placeholderTextColor={colors.textLight}
                        value={entry.unit}
                        onChangeText={(v) => setManualEntries(prev => ({ ...prev, [hormone]: { ...prev[hormone], unit: v } }))}
                      />
                    </View>
                  </View>
                ))}
              </ScrollView>
              <View style={{ flexDirection: 'row', gap: 10, marginTop: 16 }}>
                <TouchableOpacity
                  style={[styles.reanalyzeBtn, { flex: 1, borderColor: colors.textLight }]}
                  onPress={() => setShowManualModal(false)}
                >
                  <Text style={{ color: colors.textMedium, fontWeight: '600' }}>Cancel</Text>
                </TouchableOpacity>
                <TouchableOpacity
                  style={[styles.generateBtn, { flex: 1, backgroundColor: colors.primary }]}
                  onPress={handleSaveManualEntries}
                  disabled={savingManual}
                >
                  {savingManual ? <ActivityIndicator color="#fff" size="small" /> : (
                    <Text style={{ color: '#fff', fontWeight: 'bold' }}>Save</Text>
                  )}
                </TouchableOpacity>
              </View>
            </View>
          </View>
        </Modal>
          </View>
        )}
      </TouchableOpacity>
    );
  };

  return (
    <SafeAreaView style={styles.container}>
      <LinearGradient colors={colors.canvasGradient} style={{ flex: 1 }}>
        {/* Header */}
      <View style={styles.header}>
        <TouchableOpacity style={styles.backBtn} onPress={() => router.back()}>
          <Text style={styles.backBtnText}>← {t('Back', 'Back')}</Text>
        </TouchableOpacity>
        <Text style={styles.title}>{t('LabReportsTitle', 'Lab Reports 🧪')}</Text>
        <Text style={styles.subtitle}>{t('LabReportsSubtitle', 'Upload and AI-analyze your PCOS blood reports')}</Text>
      </View>

      {/* Persistent Disclaimer Banner */}
      <View style={styles.disclaimerBanner}>
        <Text style={styles.disclaimerBannerText}>
          ⚠️ {t('persistent_disclaimer_medical')}
        </Text>
      </View>

      <ScrollView
        contentContainerStyle={styles.scrollContent}
        showsVerticalScrollIndicator={false}
        refreshControl={
          <RefreshControl
            refreshing={refreshing}
            onRefresh={onRefresh}
            colors={[colors.primary]}
            tintColor={colors.primary}
          />
        }
      >
        {/* Upload Card */}
        <View style={styles.uploadCard}>
          <Text style={styles.uploadTitle}>{t('UploadReport', 'Upload a Lab Report')}</Text>
          <Text style={styles.uploadDesc}>
            {t('UploadDesc', 'Upload your blood test PDF or photo. Sakhi AI will extract hormone values and explain what they mean for your PCOS journey.')}
          </Text>
          <View style={styles.supportedFormats}>
            <Text style={styles.formatTag}>PDF</Text>
            <Text style={styles.formatTag}>JPG</Text>
            <Text style={styles.formatTag}>PNG</Text>
          </View>
          <TouchableOpacity
            style={styles.uploadButton}
            onPress={handlePickAndUpload}
            disabled={uploading}
          >
            {uploading ? (
              <ActivityIndicator color="#FFFFFF" />
            ) : (
              <Text style={styles.uploadButtonText}>{t('PickAndUpload', 'Select & Upload Report 📤')}</Text>
            )}
          </TouchableOpacity>
        </View>

        {/* Reports List */}
        <Text style={styles.sectionTitle}>{t('PastReports', 'Your Reports')}</Text>

        {loadingReports ? (
          <ActivityIndicator color={colors.primary} style={{ marginTop: 20 }} />
        ) : reports.length === 0 ? (
          <View style={styles.emptyContainer}>
            <Text style={styles.emptyText}>{t('NoReports', 'No lab reports uploaded yet.\nUpload your first report above! 🌟')}</Text>
          </View>
        ) : (
          reports.map((report) => renderReportCard(report))
        )}
      </ScrollView>
      </LinearGradient>
    </SafeAreaView>
  );
}

const getStyles = (colors: any, isDark: boolean) => StyleSheet.create({
  container: {
    flex: 1,
    backgroundColor: colors.background,
  },
  header: {
    paddingHorizontal: 20,
    paddingTop: 20,
    paddingBottom: 20,
  },
  backBtn: {
    alignSelf: 'flex-start',
    marginBottom: 10,
  },
  backBtnText: {
    fontSize: 14,
    color: colors.primary,
    fontWeight: 'bold',
  },
  title: {
    fontSize: 24,
    fontWeight: 'bold',
    color: colors.textDark,
  },
  subtitle: {
    fontSize: 14,
    color: colors.textMedium,
    marginTop: 4,
  },
  scrollContent: {
    padding: 20,
    paddingBottom: 100,
  },
  uploadCard: {
    backgroundColor: colors.card,
    borderRadius: 16,
    padding: 20,
    marginBottom: 25,
    borderWidth: 1,
    borderColor: colors.cardBorder,
    shadowColor: colors.shadow,
    shadowOffset: { width: 0, height: 4 },
    shadowOpacity: 0.08,
    shadowRadius: 8,
    elevation: 3,
  },
  uploadTitle: {
    fontSize: 18,
    fontWeight: 'bold',
    color: colors.textDark,
    marginBottom: 8,
  },
  uploadDesc: {
    fontSize: 13,
    color: colors.textMedium,
    lineHeight: 18,
    marginBottom: 16,
  },
  supportedFormats: {
    flexDirection: 'row',
    gap: 8,
    marginBottom: 20,
  },
  formatTag: {
    fontSize: 11,
    fontWeight: 'bold',
    backgroundColor: colors.primaryLight,
    color: colors.primary,
    paddingHorizontal: 8,
    paddingVertical: 4,
    borderRadius: 6,
  },
  uploadButton: {
    backgroundColor: colors.primary,
    height: 48,
    borderRadius: 12,
    justifyContent: 'center',
    alignItems: 'center',
  },
  uploadButtonText: {
    color: '#FFFFFF',
    fontSize: 15,
    fontWeight: 'bold',
  },
  sectionTitle: {
    fontSize: 18,
    fontWeight: 'bold',
    color: colors.textDark,
    marginBottom: 15,
  },
  reportCard: {
    backgroundColor: colors.card,
    borderRadius: 16,
    padding: 16,
    marginBottom: 15,
    borderWidth: 1,
    borderColor: colors.cardBorder,
    shadowColor: colors.shadow,
    shadowOffset: { width: 0, height: 2 },
    shadowOpacity: 0.06,
    shadowRadius: 6,
    elevation: 2,
  },
  reportCardSelected: {
    borderColor: colors.primary,
  },
  reportCardHeader: {
    flexDirection: 'row',
    alignItems: 'center',
  },
  reportCardIcon: {
    width: 40,
    height: 40,
    borderRadius: 20,
    backgroundColor: colors.primaryLight,
    justifyContent: 'center',
    alignItems: 'center',
    marginRight: 12,
  },
  reportIconText: {
    fontSize: 20,
  },
  reportCardMeta: {
    flex: 1,
  },
  reportCardTitle: {
    fontSize: 15,
    fontWeight: 'bold',
    color: colors.textDark,
  },
  reportCardDate: {
    fontSize: 12,
    color: colors.textLight,
    marginTop: 2,
  },
  analysisStatusBadge: {
    paddingHorizontal: 8,
    paddingVertical: 4,
    borderRadius: 8,
  },
  analysisStatusText: {
    fontSize: 11,
    fontWeight: 'bold',
  },
  analysisContainer: {
    marginTop: 16,
    borderTopWidth: 1,
    borderTopColor: colors.border,
    paddingTop: 16,
  },
  valuesSection: {
    marginBottom: 20,
  },
  sectionHeading: {
    fontSize: 15,
    fontWeight: 'bold',
    color: colors.textDark,
    marginBottom: 12,
  },
  hormoneRow: {
    flexDirection: 'row',
    justifyContent: 'space-between',
    alignItems: 'center',
    paddingVertical: 10,
    borderBottomWidth: 1,
    borderBottomColor: colors.border,
  },
  hormoneNameContainer: {
    flex: 1,
  },
  hormoneName: {
    fontSize: 14,
    fontWeight: '600',
    color: colors.textDark,
  },
  hormoneValue: {
    fontSize: 13,
    color: colors.textLight,
    marginTop: 2,
  },
  statusBadge: {
    paddingHorizontal: 10,
    paddingVertical: 4,
    borderRadius: 12,
  },
  statusBadgeText: {
    fontSize: 11,
    fontWeight: 'bold',
  },
  summarySection: {
    marginBottom: 20,
    backgroundColor: colors.background,
    padding: 16,
    borderRadius: 12,
    borderWidth: 1,
    borderColor: colors.border,
  },
  summaryText: {
    fontSize: 14,
    color: colors.textDark,
    lineHeight: 20,
  },
  pendingContainer: {
    flexDirection: 'row',
    alignItems: 'center',
    backgroundColor: colors.primaryLight,
    padding: 16,
    borderRadius: 12,
    borderWidth: 1,
    borderColor: colors.primary,
    marginBottom: 20,
  },
  pendingText: {
    fontSize: 13,
    color: colors.primary,
    marginLeft: 10,
    fontWeight: '500',
  },
  findingsSection: {
    marginBottom: 20,
    backgroundColor: colors.background,
    padding: 16,
    borderRadius: 12,
  },
  listRow: {
    flexDirection: 'row',
    marginVertical: 4,
    paddingRight: 10,
  },
  listBullet: {
    fontSize: 14,
    marginRight: 8,
  },
  listText: {
    fontSize: 14,
    color: colors.textDark,
    lineHeight: 20,
    flex: 1,
  },
  disclaimer: {
    fontSize: 11,
    color: colors.textLight,
    lineHeight: 16,
    textAlign: 'center',
    marginBottom: 20,
    fontStyle: 'italic',
  },
  reanalyzeBtn: {
    borderWidth: 1.5,
    borderColor: colors.primary,
    borderRadius: 12,
    height: 44,
    justifyContent: 'center',
    alignItems: 'center',
  },
  reanalyzeBtnText: {
    color: colors.primary,
    fontSize: 14,
    fontWeight: 'bold',
  },
  headerActions: {
    flexDirection: 'row',
    alignItems: 'center',
  },
  headerDeleteBtn: {
    padding: 6,
    borderRadius: 8,
    backgroundColor: (colors.error || '#E67E80') + '15',
  },
  emptyContainer: {
    alignItems: 'center',
    justifyContent: 'center',
    marginTop: 40,
  },
  emptyText: {
    fontSize: 14,
    color: colors.textLight,
    textAlign: 'center',
    lineHeight: 20,
  },
  disclaimerBanner: {
    backgroundColor: isDark ? '#2D1B1E' : '#FFF2F2',
    borderBottomWidth: 1,
    borderBottomColor: colors.border,
    paddingVertical: 8,
    paddingHorizontal: 16,
    alignItems: 'center',
    justifyContent: 'center',
  },
  disclaimerBannerText: {
    fontSize: 11,
    color: isDark ? '#F5C6C8' : '#422D30',
    textAlign: 'center',
    fontWeight: '600',
    lineHeight: 15,
  },
  modalOverlay: {
    flex: 1,
    backgroundColor: 'rgba(0,0,0,0.5)',
    justifyContent: 'center',
    padding: 20,
  },
  modalContent: {
    borderRadius: 16,
    padding: 20,
  },
  manualInput: {
    borderWidth: 1,
    borderRadius: 8,
    paddingHorizontal: 10,
    paddingVertical: 8,
    fontSize: 14,
  },
  generateBtn: {
    height: 44,
    borderRadius: 12,
    justifyContent: 'center' as const,
    alignItems: 'center' as const,
  },
});
