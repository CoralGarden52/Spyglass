import { useMutation } from '@tanstack/react-query';
import { Download } from 'lucide-react';
import { exportReport } from '../../services/reports';

export function ReportExportButton({
  id,
  version,
  disabled = false,
}: {
  id: string;
  version: number;
  disabled?: boolean;
}) {
  const mutation = useMutation({
    mutationFn: () => exportReport(id, version, crypto.randomUUID()),
    onSuccess: (blob) => {
      const url = URL.createObjectURL(blob);
      const link = document.createElement('a');
      link.href = url;
      link.download = `spyglass-report-${id}-v${version}.pdf`;
      link.click();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
    },
  });
  return (
    <span className="report-export-control">
      <button
        className="outline-button"
        disabled={disabled || mutation.isPending}
        onClick={() => mutation.mutate()}
      >
        <Download size={16} />
        {mutation.isPending ? '正在导出…' : '导出 PDF'}
      </button>
      {mutation.error && (
        <span role="alert" className="form-error">
          {mutation.error.message}
        </span>
      )}
    </span>
  );
}
