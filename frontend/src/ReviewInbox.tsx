import { useCallback, useEffect, useState } from 'react';
import {
  CheckCircle2,
  XCircle,
  MessageSquare,
  RefreshCw,
  ShieldCheck,
  Clock3,
  FileText,
  ChevronRight,
  AlertTriangle,
} from 'lucide-react';

import { apiCall, message } from './api';
import './ReviewInbox.css';

type VerificationCheck = {
  document_exists?: boolean | null;
  clause_exists?: boolean | null;
  document_matches?: boolean | null;
  page_matches?: boolean | null;
  offsets_valid?: boolean | null;
  source_text_matches?: boolean | null;
};

type VerificationDiagnostics = {
  outcome?: string;
  stored_verification_status?: string;
  checks?: VerificationCheck;
  issues?: string[];
};

type EvidenceSnapshot = {
  evidence_record_id?: string;
  document_name?: string;
  claim?: string;
  evidence_text?: string;
  page_number?: number;
  verification_status_at_request?: string;
  is_current_at_request?: boolean;
  verification_diagnostics?: VerificationDiagnostics;
};

type Review = {
  id: string;
  organization_id: string;
  execution_id?: string | null;
  review_type: string;
  status: string;
  reason: string;
  proposed_interpretation?: string | null;
  evidence_snapshot: EvidenceSnapshot[];
  decision_comment?: string | null;
  created_at?: string;
};

type ReviewListResponse = {
  organization_id: string;
  total: number;
  reviews: Review[];
};

type Decision =
  | 'approved'
  | 'rejected'
  | 'clarification_requested';

const statusLabel = (status: string) =>
  status
    .replaceAll('_', ' ')
    .replace(/\b\w/g, char => char.toUpperCase());

const dateLabel = (value?: string) =>
  value ? new Date(value).toLocaleString() : '—';

const checks = [
  { key: 'document_exists', label: 'Document exists' },
  { key: 'clause_exists', label: 'Clause exists' },
  { key: 'document_matches', label: 'Document matches' },
  { key: 'page_matches', label: 'Page matches' },
  { key: 'offsets_valid', label: 'Offsets valid' },
  { key: 'source_text_matches', label: 'Source text matches' },
] as const;

function VerificationDiagnostics({
  diagnostics,
}: {
  diagnostics?: VerificationDiagnostics;
}) {
  if (!diagnostics) {
    return (
      <div className="ri-diagnostics-missing">
        <AlertTriangle size={15} />
        Verification diagnostics are not available in this snapshot.
      </div>
    );
  }

  return (
    <details className="ri-diagnostics">
      <summary>
        <span>Verification diagnostics</span>
        <span className={`ri-outcome ${diagnostics.outcome || 'unknown'}`}>
          {statusLabel(diagnostics.outcome || 'unknown')}
        </span>
      </summary>

      <div className="ri-diagnostics-body">

        <div className="ri-diagnostic-status">
          <span>Stored verification status</span>
          <strong>
            {statusLabel(
              diagnostics.stored_verification_status || 'not available'
            )}
          </strong>
        </div>

        <div className="ri-check-grid">
          {checks.map(({ key, label }) => {
            const value = diagnostics.checks?.[key];

            return (
              <div
                key={key}
                className={`ri-check ${
                  value === true
                    ? 'pass'
                    : value === false
                      ? 'fail'
                      : 'unknown'
                }`}
              >
                {value === true ? (
                  <CheckCircle2 size={15} />
                ) : value === false ? (
                  <XCircle size={15} />
                ) : (
                  <AlertTriangle size={15} />
                )}

                <span>{label}</span>

                <strong>
                  {value === true
                    ? 'Pass'
                    : value === false
                      ? 'Fail'
                      : 'N/A'}
                </strong>
              </div>
            );
          })}
        </div>

        <div className="ri-issues">
          <strong>Verification issues</strong>

          {diagnostics.issues?.length ? (
            <ul>
              {diagnostics.issues.map((issue, index) => (
                <li key={`${index}-${issue}`}>{issue}</li>
              ))}
            </ul>
          ) : (
            <p>No issue messages returned.</p>
          )}
        </div>

      </div>
    </details>
  );
}

export default function ReviewInbox({ org }: { org: string }) {
  const [reviews, setReviews] = useState<Review[]>([]);
  const [selected, setSelected] = useState<Review | null>(null);

  const [filter, setFilter] = useState('pending');
  const [comment, setComment] = useState('');

  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);

  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');

  const loadReviews = useCallback(async () => {
    setLoading(true);
    setError('');

    try {
      const result = await apiCall.reviews(
        org,
        filter
      ) as ReviewListResponse;

      const items = result.reviews || [];

      setReviews(items);

      setSelected(current => {
        if (!current) return items[0] || null;

        return (
          items.find(item => item.id === current.id) ||
          items[0] ||
          null
        );
      });
    } catch (err) {
      setError(message(err));
    } finally {
      setLoading(false);
    }
  }, [org, filter]);

  useEffect(() => {
    void loadReviews();
  }, [loadReviews]);

  const selectReview = (review: Review) => {
    setSelected(review);
    setComment('');
    setError('');
    setNotice('');
  };

  const submitDecision = async (decision: Decision) => {
    if (!selected) return;

    if (decision !== 'approved' && !comment.trim()) {
      setError('Please add a comment explaining this decision.');
      return;
    }

    setSaving(true);
    setError('');
    setNotice('');

    try {
      const updated = await apiCall.decideReview(
        org,
        selected.id,
        {
          decision,
          comment: comment.trim(),
        }
      ) as Review;

      setSelected(updated);

      setNotice(
        decision === 'approved'
          ? 'Review approved. The execution remains paused until it is explicitly resumed and evidence is reverified.'
          : decision === 'rejected'
            ? 'Review rejected. The linked execution has been cancelled where applicable.'
            : 'Clarification requested. The review remains open.'
      );

      setComment('');

      await loadReviews();
    } catch (err) {
      setError(message(err));
    } finally {
      setSaving(false);
    }
  };

  const canDecide =
    selected?.status === 'pending' ||
    selected?.status === 'clarification_requested';

  return (
    <main className="ri-page">

      {/* PAGE HEADER */}

      <header className="ri-heading">
        <div>
          <small>HUMAN GOVERNANCE</small>
          <h1>Review Inbox</h1>
          <p>
            Review evidence, inspect proposed interpretations
            and make accountable decisions.
          </p>
        </div>

        <button
          className="btn secondary"
          onClick={() => void loadReviews()}
          disabled={loading}
        >
          <RefreshCw size={15} />
          Refresh
        </button>
      </header>

      {/* FILTERS */}

      <nav className="ri-filters">
        {[
          'pending',
          'approved',
          'rejected',
          'clarification_requested',
          'cancelled',
        ].map(status => (
          <button
            type="button"
            key={status}
            className={`ri-filter ${
              filter === status ? 'active' : ''
            }`}
            onClick={() => setFilter(status)}
          >
            {statusLabel(status)}
          </button>
        ))}
      </nav>

      {notice && (
        <div className="notice success">{notice}</div>
      )}

      {error && (
        <div className="notice error">{error}</div>
      )}

      {loading ? (
        <div className="loading">
          <span className="loader" />
          Loading review requests…
        </div>
      ) : (

        /* MAIN TWO-COLUMN LAYOUT */

        <div className="ri-layout">

          {/* LEFT: REVIEW QUEUE */}

          <section className="panel ri-queue">

            <div className="ri-section-heading">
              <div>
                <small>WORK QUEUE</small>
                <h3>Review requests</h3>
              </div>

              <span className="review-count">
                {reviews.length}
              </span>
            </div>

            {reviews.length === 0 ? (
              <div className="empty">
                <ShieldCheck />
                <h3>No review requests</h3>
                <p>
                  There are no requests in this status category.
                </p>
              </div>
            ) : (

              <div className="ri-card-list">

                {reviews.map(review => (
                  <button
                    type="button"
                    key={review.id}
                    className={`ri-review-card ${
                      selected?.id === review.id
                        ? 'selected'
                        : ''
                    }`}
                    aria-pressed={selected?.id === review.id}
                    onClick={() => selectReview(review)}
                  >

                    <div className="ri-card-top">
                      <span className={`status-pill ${review.status}`}>
                        {statusLabel(review.status)}
                      </span>

                      <small>
                        {dateLabel(review.created_at)}
                      </small>
                    </div>

                    <strong>
                      {statusLabel(review.review_type)}
                    </strong>

                    <p className="ri-card-reason">
                      {review.reason}
                    </p>

                    <div className="ri-card-bottom">
                      <span>
                        <FileText size={13} />
                        {review.evidence_snapshot?.length || 0}
                        {' '}evidence items
                      </span>

                      {review.execution_id && (
                        <span>
                          <Clock3 size={13} />
                          Execution linked
                        </span>
                      )}
                    </div>

                    <span className="ri-view-link">
                      View details
                      <ChevronRight size={14} />
                    </span>

                  </button>
                ))}

              </div>
            )}

          </section>

          {/* RIGHT: REVIEW DETAILS */}

          <section className="panel ri-detail">

            {!selected ? (
              <div className="empty">
                <MessageSquare />
                <h3>Select a review request</h3>
                <p>
                  Choose a request from the queue to inspect its details.
                </p>
              </div>
            ) : (

              <>

                <div className="ri-detail-header">
                  <div>
                    <small>REVIEW DETAILS</small>
                    <h2>
                      {statusLabel(selected.review_type)}
                    </h2>
                  </div>

                  <span className={`status-pill ${selected.status}`}>
                    {statusLabel(selected.status)}
                  </span>
                </div>

                {/* REVIEW INFORMATION */}

                <div className="ri-info">

                  <div>
                    <small>REASON FOR REVIEW</small>
                    <p>{selected.reason}</p>
                  </div>

                  {selected.proposed_interpretation && (
                    <div>
                      <small>PROPOSED INTERPRETATION</small>
                      <p>{selected.proposed_interpretation}</p>
                    </div>
                  )}

                  <div>
                    <small>CREATED</small>
                    <p>{dateLabel(selected.created_at)}</p>
                  </div>

                  {selected.execution_id && (
                    <div>
                      <small>LINKED EXECUTION</small>
                      <p className="review-id">
                        {selected.execution_id}
                      </p>
                    </div>
                  )}

                </div>

                {/* EVIDENCE */}

                <section className="ri-evidence-section">

                  <div className="ri-section-heading">
                    <div>
                      <small>SOURCE MATERIAL</small>
                      <h3>Evidence snapshot</h3>
                    </div>

                    <span className="review-count">
                      {selected.evidence_snapshot?.length || 0}
                    </span>
                  </div>

                  {!selected.evidence_snapshot?.length ? (
                    <p className="ri-muted">
                      No evidence snapshot was attached.
                    </p>
                  ) : (

                    selected.evidence_snapshot.map(
                      (evidence, index) => (

                        <article
                          className="ri-evidence-card"
                          key={
                            evidence.evidence_record_id || index
                          }
                        >

                          <div className="ri-evidence-title">
                            <FileText size={16} />

                            <strong>
                              {evidence.document_name ||
                                `Evidence ${index + 1}`}
                            </strong>

                            <span className="ri-evidence-index">
                              #{index + 1}
                            </span>
                          </div>

                          {evidence.claim && (
                            <p className="ri-claim">
                              <strong>Claim:</strong>{' '}
                              {evidence.claim}
                            </p>
                          )}

                          {evidence.evidence_text && (
                            <blockquote>
                              {evidence.evidence_text}
                            </blockquote>
                          )}

                          <div className="ri-evidence-meta">

                            {evidence.page_number != null && (
                              <span>
                                Page {evidence.page_number}
                              </span>
                            )}

                            {evidence.verification_status_at_request && (
                              <span>
                                Verification:{' '}
                                {statusLabel(
                                  evidence.verification_status_at_request
                                )}
                              </span>
                            )}

                            {evidence.is_current_at_request === false && (
                              <span>
                                Not current at request time
                              </span>
                            )}

                          </div>

                          {/* DIAGNOSTICS */}

                          <VerificationDiagnostics
                            diagnostics={
                              evidence.verification_diagnostics
                            }
                          />

                        </article>
                      )
                    )
                  )}

                </section>

                {/* PREVIOUS DECISION */}

                {selected.decision_comment && (
                  <div className="ri-decision-history">
                    <small>PREVIOUS DECISION COMMENT</small>
                    <p>{selected.decision_comment}</p>
                  </div>
                )}

                {/* DECISION ACTIONS */}

                {canDecide ? (

                  <div className="ri-decision">

                    <label htmlFor="review-comment">
                      Decision comment
                    </label>

                    <textarea
                      id="review-comment"
                      value={comment}
                      onChange={event =>
                        setComment(event.target.value)
                      }
                      placeholder="Record the reasoning behind your decision…"
                      rows={4}
                    />

                    <div className="ri-decision-actions">

                      <button
                        className="btn primary"
                        disabled={saving}
                        onClick={() =>
                          void submitDecision('approved')
                        }
                      >
                        <CheckCircle2 size={15} />
                        Approve
                      </button>

                      <button
                        className="btn secondary"
                        disabled={saving}
                        onClick={() =>
                          void submitDecision(
                            'clarification_requested'
                          )
                        }
                      >
                        <MessageSquare size={15} />
                        Request clarification
                      </button>

                      <button
                        className="btn danger"
                        disabled={saving}
                        onClick={() =>
                          void submitDecision('rejected')
                        }
                      >
                        <XCircle size={15} />
                        Reject
                      </button>

                    </div>

                  </div>

                ) : (

                  <div className="notice info">
                    This review has been resolved or cancelled.
                    No further decision can be submitted in its
                    current state.
                  </div>

                )}

              </>
            )}

          </section>

        </div>
      )}

    </main>
  );
}