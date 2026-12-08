"""
Topic Research — fetches live search results for a topic.

Uses DuckDuckGo's search API (ddgs library) to find relevant articles, news,
and technical documentation. Returns structured results with source attribution
for grounded, factual video content generation.

Usage
-----
    from research import TopicResearch
    r = TopicResearch()
    summary = r.research("What is a GPU and why is it important for AI?")
    print(summary)
    
    # Get structured results
    snippets = r.search_snippets("PHP shell vulnerabilities", num_results=5)
    for s in snippets:
        print(s['title'], s['url'])
"""

from __future__ import annotations

import re
import time
from typing import List, Dict, Any, Optional

try:
    from ddgs import DDGS
    HAS_DDGS = True
except ImportError:
    HAS_DDGS = False

try:
    import requests
    HAS_REQUESTS = True
except ImportError:
    HAS_REQUESTS = False


class TopicResearch:
    """
    Lightweight web research tool using DuckDuckGo search API.

    Public methods
    --------------
    research(topic: str, num_results: int = 5) -> str
        Returns a paragraph summarising the top search snippets.
    search_snippets(topic: str, num_results: int = 5) -> list[dict]
        Raw structured results: [{"title":..., "snippet":..., "url":..., "source":...}]
    search_ddg(queries, num_results_per_query: int = 3)
        Compat shim for topics.py trending fallback.
    """

    def __init__(self, delay: float = 0.5):
        self.delay = delay
        self.ddgs = None
        if HAS_DDGS:
            self.ddgs = DDGS()

    def research(self, topic: str, num_results: int = 5) -> str:
        """
        Ask DuckDuckGo for the topic and return a compact summary.
        """
        if not HAS_DDGS or self.ddgs is None:
            return ""

        snippets = self.search_snippets(topic, num_results)
        if not snippets:
            return ""

        parts = []
        for i, s in enumerate(snippets, 1):
            parts.append(f"[{i}] {s['title']}: {s['snippet']} (Source: {s['url']})")
        research_text = " | ".join(parts)

        # Keep it under ~2000 chars so it fits comfortably in prompts
        if len(research_text) > 2000:
            research_text = research_text[:1997] + "..."

        return research_text

    def search_snippets(self, topic: str, num_results: int = 5) -> List[Dict[str, Any]]:
        """
        Return a list of {title, snippet, url, source} dicts from DuckDuckGo.
        """
        if not HAS_DDGS or self.ddgs is None:
            return []

        results = []
        try:
            # Simplify the query for better search results
            stop_words = {'the', 'a', 'an', 'is', 'are', 'was', 'were', 'be', 'been', 'being',
                          'have', 'has', 'had', 'do', 'does', 'did', 'will', 'would', 'could',
                          'should', 'may', 'might', 'must', 'shall', 'can', 'need', 'dare',
                          'ought', 'used', 'to', 'of', 'in', 'for', 'on', 'with', 'at', 'by',
                          'from', 'as', 'into', 'through', 'during', 'before', 'after', 'above',
                          'below', 'between', 'under', 'again', 'further', 'then', 'once', 'here',
                          'there', 'when', 'where', 'why', 'how', 'all', 'each', 'few', 'more',
                          'most', 'other', 'some', 'such', 'no', 'nor', 'not', 'only', 'own',
                          'same', 'so', 'than', 'too', 'very', 'just', 'and', 'but', 'if', 'or',
                          'because', 'until', 'while', 'about', 'against', 'among', 'throughout',
                          'despite', 'towards', 'upon', 'concerning', 'definition', 'what', 'types',
                          'vs', 'versus', 'explained', 'guide', 'tutorial', 'overview',
                          'introduction', 'basics', 'fundamentals'}
            
            # Clean the topic - remove special characters and colons
            clean_topic = re.sub(r'[^\\w\\s]', ' ', topic.lower())
            words = clean_topic.split()
            key_terms = [w for w in words if w not in stop_words and len(w) > 2]
            simplified_query = ' '.join(key_terms[:4]) if key_terms else topic
            
            # Try multiple search variations for better coverage
            search_variations = [
                simplified_query,
                ' '.join(key_terms[:3]) if len(key_terms) >= 3 else simplified_query,
                ' '.join(key_terms[:2]) if len(key_terms) >= 2 else simplified_query,
            ]
            search_variations = list(dict.fromkeys([q for q in search_variations if q]))

            for search_query in search_variations:
                try:
                    search_results = list(self.ddgs.text(
                        search_query,
                        max_results=max(1, num_results // len(search_variations))
                    ))
                    
                    for result in search_results:
                        if not result.get('title'):
                            continue
                        
                        title = result.get('title', '').strip()
                        snippet = result.get('body', '') or result.get('abstract', '')
                        url = result.get('href', '') or result.get('url', '')
                        
                        if not title or not url:
                            continue
                        
                        # Skip obviously non-technical content
                        title_lower = title.lower()
                        if any(skip_term in title_lower for skip_term in [
                            'funny', 'meme', 'joke', 'cat', 'dog', 'viral', 
                            'entertainment', 'gaming', 'sports', 'celebrity'
                        ]):
                            continue
                        
                        results.append({
                            "title": title,
                            "snippet": snippet[:500] if snippet else "",  # Limit snippet length
                            "url": url,
                            "source": "DuckDuckGo",
                            "query": search_query,
                        })
                    
                    time.sleep(0.3)  # Be respectful to the search API
                    
                except Exception as e:
                    print(f"[research] Search failed for '{search_query}': {e}")
                    continue
            
        except Exception as exc:
            print(f"[research] DuckDuckGo search failed: {exc}")
            return []

        # Deduplicate by URL
        seen_urls = set()
        unique_results = []
        for r in results:
            if r['url'] not in seen_urls:
                seen_urls.add(r['url'])
                unique_results.append(r)
        
        return unique_results[:num_results]

    def search_news(self, topic: str, num_results: int = 5) -> List[Dict[str, Any]]:
        """
        Search for news articles related to a topic.
        """
        if not HAS_DDGS or self.ddgs is None:
            return []

        results = []
        try:
            search_results = list(self.ddgs.news(
                topic,
                max_results=num_results
            ))
            
            for result in search_results:
                if not result.get('title'):
                    continue
                
                results.append({
                    "title": result.get('title', '').strip(),
                    "snippet": result.get('body', '') or result.get('abstract', ''),
                    "url": result.get('url', '') or result.get('href', ''),
                    "source": result.get('source', 'News'),
                    "date": result.get('date', ''),
                    "query": topic,
                })
                
        except Exception as exc:
            print(f"[research] News search failed: {exc}")
            return []

        return results

    def search_ddg(self, queries, num_results_per_query: int = 3):
        """Compat shim for topics.py trending fallback."""
        out = []
        qs = queries if isinstance(queries, list) else [queries]
        for q in qs:
            for r in self.search_snippets(q, num_results=num_results_per_query):
                out.append({"title": r["title"], "body": r["snippet"], "href": r["url"]})
            time.sleep(self.delay)
        return out

    def extract_source_content(self, url: str) -> str:
        """
        Extract readable content from a URL.
        Note: This is a simplified implementation.
        """
        if not HAS_REQUESTS:
            return ""
        
        try:
            import requests
            response = requests.get(url, timeout=10, headers={
                'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'
            })
            response.raise_for_status()
            
            # Basic content extraction
            content = response.text
            
            # Remove HTML tags
            import re
            text = re.sub(r'<script[^>]*>.*?</script>', '', content, flags=re.DOTALL)
            text = re.sub(r'<style[^>]*>.*?</style>', '', text, flags=re.DOTALL)
            text = re.sub(r'<[^>]+>', ' ', text)
            text = re.sub(r'\s+', ' ', text)
            
            # Limit length
            return text[:2000].strip()
            
        except Exception as e:
            print(f"[research] Failed to extract content from {url}: {e}")
            return ""


def validate_research_quality(
    snippets: List[Dict[str, Any]],
    min_sources: int = 2,
    min_snippet_length: int = 50
) -> Dict[str, Any]:
    """
    Validate the quality of research results.
    
    Args:
        snippets: List of research snippets
        min_sources: Minimum number of independent sources required
        min_snippet_length: Minimum length for a valid snippet
    
    Returns:
        Dictionary with validation results and quality score
    """
    validation = {
        'is_valid': False,
        'quality_score': 0.0,
        'num_sources': len(snippets),
        'avg_snippet_length': 0,
        'has_urls': False,
        'issues': [],
        'recommendations': []
    }
    
    if not snippets:
        validation['issues'].append("No research results found")
        return validation
    
    # Calculate average snippet length
    total_length = sum(len(s.get('snippet', '')) for s in snippets)
    validation['avg_snippet_length'] = total_length / len(snippets)
    
    # Check for URLs (source attribution)
    has_urls = any(s.get('url') for s in snippets)
    validation['has_urls'] = has_urls
    
    # Check source diversity
    unique_sources = set(s.get('source', 'unknown') for s in snippets)
    validation['unique_sources'] = len(unique_sources)
    
    # Calculate quality score
    score = 0.0
    
    # Source count
    if len(snippets) >= min_sources:
        score += 2.0
    else:
        validation['issues'].append(f"Only {len(snippets)} sources found, need at least {min_sources}")
    
    # Snippet quality
    if validation['avg_snippet_length'] >= min_snippet_length:
        score += 2.0
    else:
        validation['issues'].append(f"Snippets too short (avg {validation['avg_snippet_length']:.0f} chars)")
    
    # Source attribution
    if has_urls:
        score += 2.0
    else:
        validation['issues'].append("No source URLs found")
    
    # Source diversity
    if len(unique_sources) >= 2:
        score += 2.0
    else:
        validation['recommendations'].append("Consider diversifying sources")
    
    # Content quality (check for technical terms)
    tech_terms = ['python', 'security', 'code', 'function', 'api', 'data', 'system', 'network']
    tech_count = sum(1 for s in snippets 
                     if any(term in s.get('snippet', '').lower() for term in tech_terms))
    if tech_count >= len(snippets) // 2:
        score += 2.0
    else:
        validation['recommendations'].append("Content may lack technical depth")
    
    validation['quality_score'] = min(score, 10.0)
    validation['is_valid'] = validation['quality_score'] >= 6.0
    
    return validation


# For backward compatibility
search = TopicResearch().search_snippets
find_content = TopicResearch().research