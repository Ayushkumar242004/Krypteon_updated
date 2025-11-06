'use client';
import React, { useState, useEffect } from 'react';
import axios from 'axios';

interface LinkItem {
  title: string;
  url: string;
  description: string;
  channel?: string;
  duration?: string;
  views?: string;
}

interface AnalysisData {
  issues: Array<{
    snippet: string;
    kb_hits: Array<{
      swc_id?: string;
      title: string;
      source?: string;
    }>;
    severity: string;
    suggestion?: string | {
      raw?: string;
      patched_code?: string;
      natural_language?: string;
    };
  }>;
  summary: {
    High: number;
    Medium: number;
    Low: number;
    total: number;
  };
}

const LearningPage: React.FC = () => {
  const [youtubeLinks, setYoutubeLinks] = useState<LinkItem[]>([]);
  const [articleLinks, setArticleLinks] = useState<LinkItem[]>([]);
  const [loading, setLoading] = useState<'youtube' | 'articles' | null>(null);
  const [error, setError] = useState<string>('');
  const [hasAnalysisData, setHasAnalysisData] = useState<boolean>(false);

  useEffect(() => {
    // Check if analysis data exists in session storage
    const analysisResult = sessionStorage.getItem('analysisResult');
    setHasAnalysisData(!!analysisResult);
  }, []);

  const getAnalysisData = (): AnalysisData | null => {
    try {
      const analysisResult = sessionStorage.getItem('analysisResult');
      if (analysisResult) {
        return JSON.parse(analysisResult);
      }
    } catch (error) {
      console.error('Error parsing analysis data:', error);
    }
    return null;
  };

  const fetchYouTubeLinks = async () => {
    const analysisData = getAnalysisData();
    if (!analysisData) {
      setError('No analysis data found in session storage');
      return;
    }

    setLoading('youtube');
    setError('');

    try {
      const response = await axios.post('http://localhost:8000/get-youtube-links-from-analysis', analysisData);
      setYoutubeLinks(response.data.youtube_links || []);
    } catch (err: any) {
      setError(`Failed to fetch YouTube links: ${err.message}`);
      console.error('Error fetching YouTube links:', err);
    } finally {
      setLoading(null);
    }
  };

  const fetchArticleLinks = async () => {
    const analysisData = getAnalysisData();
    if (!analysisData) {
      setError('No analysis data found in session storage');
      return;
    }

    setLoading('articles');
    setError('');

    try {
      const response = await axios.post('http://localhost:8000/get-article-links-from-analysis', analysisData);
      setArticleLinks(response.data.article_links || []);
    } catch (err: any) {
      setError(`Failed to fetch article links: ${err.message}`);
      console.error('Error fetching article links:', err);
    } finally {
      setLoading(null);
    }
  };

  const clearResults = () => {
    setYoutubeLinks([]);
    setArticleLinks([]);
    setError('');
  };

  if (!hasAnalysisData) {
    return (
      <div className="min-h-screen bg-gray-50 flex items-center justify-center p-4">
        <div className="bg-white rounded-lg shadow-md p-8 max-w-md text-center">
          <h1 className="text-2xl font-bold text-gray-800 mb-4">Learning Resources</h1>
          <p className="text-gray-600 mb-4">
            No analysis data found. Please analyze a smart contract first to get personalized learning resources.
          </p>
          <button
            onClick={() => window.location.href = '/'}
            className="bg-blue-500 hover:bg-blue-600 text-white font-medium py-2 px-4 rounded-lg transition-colors"
          >
            Go to Analyzer
          </button>
        </div>
      </div>
    );
  }

  return (
    <div className="min-h-screen bg-gray-50 p-4">
      <div className="max-w-4xl mx-auto">
        {/* Header */}
        <div className="text-center mb-8">
          <h1 className="text-3xl font-bold text-gray-800 mb-2">Smart Contract Learning Resources</h1>
          <p className="text-gray-600">
            Get personalized learning materials based on your analysis results
          </p>
        </div>

        {/* Error Display */}
        {error && (
          <div className="bg-red-50 border border-red-200 rounded-lg p-4 mb-6">
            <p className="text-red-700">{error}</p>
          </div>
        )}

        {/* Control Buttons */}
        <div className="bg-white rounded-lg shadow-md p-6 mb-6">
          <div className="flex flex-col sm:flex-row gap-4 justify-center">
            <button
              onClick={fetchYouTubeLinks}
              disabled={loading !== null}
              className="bg-red-500 hover:bg-red-600 disabled:bg-red-300 text-white font-medium py-3 px-6 rounded-lg transition-colors flex items-center justify-center"
            >
              {loading === 'youtube' ? (
                <>
                  <div className="animate-spin rounded-full h-4 w-4 border-b-2 border-white mr-2"></div>
                  Loading...
                </>
              ) : (
                'Get YouTube Videos'
              )}
            </button>

            <button
              onClick={fetchArticleLinks}
              disabled={loading !== null}
              className="bg-green-600 hover:bg-green-700 disabled:bg-green-300 text-white font-medium py-3 px-6 rounded-lg transition-colors flex items-center justify-center"
            >
              {loading === 'articles' ? (
                <>
                  <div className="animate-spin rounded-full h-4 w-4 border-b-2 border-white mr-2"></div>
                  Loading...
                </>
              ) : (
                'Get Articles'
              )}
            </button>

            {(youtubeLinks.length > 0 || articleLinks.length > 0) && (
              <button
                onClick={clearResults}
                className="bg-gray-500 hover:bg-gray-600 text-white font-medium py-3 px-6 rounded-lg transition-colors"
              >
                Clear Results
              </button>
            )}
          </div>
        </div>

        {/* Results Grid */}
        <div className="grid md:grid-cols-2 gap-6">
          {/* YouTube Links */}
          {youtubeLinks.length > 0 && (
            <div className="bg-white rounded-lg shadow-md p-6">
              <h2 className="text-xl font-bold text-gray-800 mb-4 flex items-center">
                <span className="text-red-500 mr-2">▶</span>
                YouTube Videos
              </h2>
              <div className="space-y-4">
                {youtubeLinks.map((link, index) => (
                  <div key={index} className="border border-gray-200 rounded-lg p-4 hover:border-red-200 transition-colors">
                    <h3 className="font-semibold text-gray-800 mb-2">{link.title}</h3>
                    <p className="text-gray-600 text-sm mb-3">{link.description}</p>
                    <div className="flex justify-between items-center text-xs text-gray-500 mb-2">
                      {link.channel && <span>Channel: {link.channel}</span>}
                      {link.duration && <span>Duration: {link.duration}</span>}
                      {link.views && <span>{link.views}</span>}
                    </div>
                    <a
                      href={link.url}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="inline-flex items-center text-red-500 hover:text-red-600 font-medium text-sm"
                    >
                      Watch Video →
                    </a>
                  </div>
                ))}
              </div>
            </div>
          )}

          {/* Article Links */}
          {articleLinks.length > 0 && (
            <div className="bg-white rounded-lg shadow-md p-6">
              <h2 className="text-xl font-bold text-gray-800 mb-4 flex items-center">
                <span className="text-green-600 mr-2">📚</span>
                Articles & Documentation
              </h2>
              <div className="space-y-4">
                {articleLinks.map((link, index) => (
                  <div key={index} className="border border-gray-200 rounded-lg p-4 hover:border-green-200 transition-colors">
                    <h3 className="font-semibold text-gray-800 mb-2">{link.title}</h3>
                    <p className="text-gray-600 text-sm mb-3">{link.description}</p>
                    <a
                      href={link.url}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="inline-flex items-center text-green-600 hover:text-green-700 font-medium text-sm"
                    >
                      Read Article →
                    </a>
                  </div>
                ))}
              </div>
            </div>
          )}
        </div>

        {/* Empty State */}
        {youtubeLinks.length === 0 && articleLinks.length === 0 && !loading && (
          <div className="bg-white rounded-lg shadow-md p-8 text-center">
            <div className="text-gray-400 mb-4 text-6xl">🎓</div>
            <h3 className="text-lg font-medium text-gray-700 mb-2">No Learning Resources Yet</h3>
            <p className="text-gray-500">
              Click the buttons above to get personalized YouTube videos and articles based on your analysis results.
            </p>
          </div>
        )}
      </div>
    </div>
  );
};

export default LearningPage;