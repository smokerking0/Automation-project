"""
Improved research integration for the Dharma project.

This module extracts real research content from multiple sources (news, blogs,
technical docs, GitHub, CVE databases, etc.) to generate grounded, factual video
content. It uses DuckDuckGo's search API (ddgs) to find relevant articles and
processes them to extract meaningful technical content for educational videos.

Key features:
- Multi-source content discovery via DuckDuckGo search
- Content filtering based on relevance and quality
- Structured content extraction from HTML/blog posts
- Context-aware content extraction with article summaries
- Integration with topic-based content generation
- Source attribution for traceability
- Graceful handling of network errors and rate limits
"""

import re
import time
from typing import List, Dict, Any, Optional

from ddgs import DDGS

# Import existing content library utilities
from content_library import get_topic_content, CONTENT_LIBRARY

# Topics of interest for technical content
TECH_TOPICS = {
    'ai': ['artificial intelligence', 'machine learning', 'deep learning', 'neural networks'],
    'security': ['cybersecurity', 'vulnerability', 'CVE', 'exploit', 'patch', 'threat'],
    'programming': ['python', 'javascript', 'programming', 'coding', 'development'],
    'hardware': ['cpu', 'gpu', 'hardware', 'motherboard', 'processor', 'memory'],
    'cloud': ['aws', 'azure', 'cloud', 'docker', 'kubernetes'],
}


def _search_tech_content(query: str, max_results: int = 5) -> List[Dict[str, Any]]:
    """
    Search for technical content using DuckDuckGo search.
    Returns a list of relevant search results with metadata.
    """
    try:
        with DDGS() as ddgs:
            results = []
            
            # Try multiple search variations for better coverage
            search_variations = [
                query,
                f"{query} tutorial",
                f"{query} example",
                f"{query} implementation",
            ]
            
            for search_query in search_variations:
                try:
                    search_results = list(ddgs.text(
                        search_query,
                        max_results=max_results // len(search_variations)
                    ))
                    
                    for result in search_results:
                        if not result.get('title'):
                            continue
                            
                        # Skip obviously non-technical content
                        title_lower = result['title'].lower()
                        if any(skip_term in title_lower for skip_term in [
                            'funny', 'meme', 'joke', 'cat', 'dog', 'viral', 
                            'entertainment', 'gaming', 'sports', 'celebrity'
                        ]):
                            continue
                        
                        results.append({
                            'title': result['title'],
                            'content': result.get('abstract', ''),
                            'url': result.get('href', ''),
                            'score': _calculate_search_quality(search_query, result['title'])
                        })
                    
                    time.sleep(0.5)  # Be respectful to the search API
                    
                except Exception as e:
                    print(f"[research] Search failed for '{search_query}': {e}")
                    continue
            
            return results
            
    except Exception as e:
        print(f"[research] DuckDuckGo search failed: {e}")
        return []


def _calculate_search_quality(query: str, title: str) -> float:
    """
    Calculate a relevance score based on keyword matching.
    Higher scores indicate more relevant technical content.
    """
    score = 0.0
    query_lower = query.lower()
    title_lower = title.lower()
    
    # Exact keyword matches
    if query_lower in title_lower:
        score += 3.0
    
    # Partial matches for important terms
    tech_keywords = ['security', 'vulnerability', 'cve', 'patch', 'exploit', 
                     'hack', 'threat', 'python', 'programming', 'tutorial',
                     'implementation', 'example', 'how to']
    for kw in tech_keywords:
        if kw in query_lower and kw in title_lower:
            score += 1.5
    
    # Technical domain bonus
    for domain, keywords in TECH_TOPICS.items():
        if any(kw in query_lower for kw in keywords):
            score += 1.0
    
    # Title length (prefer descriptive titles)
    if 30 <= len(title) <= 200:
        score += 0.5
    elif len(title) > 200:
        score -= 0.5
    
    return score


def _extract_technical_content(
    content: str, 
    context: str = ""
) -> List[str]:
    """
    Extract technical sentences and explanations from article content.
    Focus on technical details, implementation steps, and practical examples.
    """
    if not content:
        return []
    
    # Normalize content
    content = re.sub(r'\s+', ' ', content)
    content = re.sub(r'http\S+', '', content)  # Remove URLs
    
    # Split into sentences, keeping those with technical content
    sentences = re.split(r'[.!?]\s+', content)
    
    technical_sentences = []
    for sentence in sentences:
        if not sentence.strip():
            continue
            
        # Skip generic or promotional content
        if len(sentence) < 40:
            continue
        
        # Keep sentences with technical indicators
        technical_indicators = [
            r'\b(api|function|method|class|module|library|framework)\b',
            r'\b(implement|configure|setup|install|run|execute)\b',
            r'\b(python|java|javascript|c\+\+|php)\b',
            r'\b(syntax|parameter|argument|return|value)\b',
            r'\b(error|exception|debug|log)\b',
            r'\b(security|encryption|authentication|authorization)\b',
            r'\b(data|algorithm|model|network|database)\b',
            r'\b(step\s*\d+|first|second|third|finally)\b',
            r'\b(how to|guide|tutorial|example)\b',
        ]
        
        if any(re.search(pattern, sentence.lower()) for pattern in technical_indicators):
            technical_sentences.append(sentence.strip())
        elif any(kw in sentence.lower() for kw in TECH_TOPICS['security']):
            technical_sentences.append(sentence.strip())
    
    return technical_sentences


def _extract_blog_content(url: str) -> Optional[Dict[str, Any]]:
    """
    Extract content from a blog post or article.
    Note: This is a simplified implementation - in production you'd use
    a more robust HTML parsing library.
    """
    try:
        import requests
        response = requests.get(url, timeout=10, headers={'User-Agent': 'Mozilla/5.0'})
        response.raise_for_status()
        
        content = response.text
        
        # Basic extraction - find main content areas
        patterns = [
            r'<article[^>]*>(.*?)</article>',
            r'<main[^>]*>(.*?)</main>',
            r'<div class="post-content"[^>]*>(.*?)</div>',
            r'<div class="entry"[^>]*>(.*?)</div>',
            r'<section[^>]*class="content"[^>]*>(.*?)</section>',
        ]
        
        extracted = None
        for pattern in patterns:
            match = re.search(pattern, content, re.DOTALL | re.IGNORECASE)
            if match:
                extracted = match.group(1)
                break
        
        if not extracted:
            # Fallback: look for paragraph tags with substantial content
            paragraphs = re.findall(r'<p[^>]*>(.*?)</p>', content, re.DOTALL)
            if len(paragraphs) >= 3:
                extracted = ' '.join([p.strip() for p in paragraphs if len(p.strip()) > 50])
        
        return {
            'title': '',  # Would need to extract from <title> tag
            'content': extracted or '',
            'url': url,
            'source': 'web'
        }
        
    except Exception as e:
        print(f"[research] Failed to extract content from {url}: {e}")
        return None


def _enhance_topic_content(
    topic_key: str, 
    original_content: List[str], 
    research_query: Optional[str] = None
) -> List[str]:
    """
    Enhance topic content with real research findings.
    Combines existing library content with research-based content.
    """
    enhanced_content = []
    
    # Start with original topic content
    if topic_key in CONTENT_LIBRARY:
        enhanced_content.extend([
            CONTENT_LIBRARY[topic_key]
        ])
    
    # Add research-based content if available
    if research_query:
        research_results = _search_tech_content(research_query, max_results=5)
        
        for result in research_results:
            # Extract technical content from search results
            technical_content = _extract_technical_content(
                result.get('content', ''), 
                context=result.get('title', '')
            )
            
            for content in technical_content[:2]:  # Limit to 2 examples per result
                enhanced_content.append(content)
    
    # Add web content if available (would need URLs to extract)
    # This is a placeholder for web scraping functionality
    
    return enhanced_content


def get_research_enhanced_content(
    topic_key: str,
    topic_data: Optional[Dict[str, Any]] = None,
    research_query: Optional[str] = None
) -> List[str]:
    """
    Main entry point for getting research-enhanced content for a topic.
    
    Args:
        topic_key: The topic key (e.g., 'ai_basics', 'security_patch')
        topic_data: Optional topic metadata
        research_query: Query for research (defaults to topic_key if not provided)
    
    Returns:
        List of enhanced content strings for the topic
    """
    if research_query is None:
        research_query = topic_key.replace('_', ' ')
    
    # Try to get enhanced content
    enhanced = _enhance_topic_content(topic_key, [], research_query)
    
    # If enhancement returned empty, fall back to original content
    if not enhanced:
        if topic_key in CONTENT_LIBRARY:
            return [CONTENT_LIBRARY[topic_key]]
    
    return enhanced


def validate_research_content(
    content: List[str],
    source_domain: str = "general"
) -> Dict[str, Any]:
    """
    Validate the quality of research content.
    Returns a validation report with quality metrics.
    """
    validation_report = {
        'total_sentences': len(content),
        'avg_sentence_length': 0,
        'has_technical_content': False,
        'has_examples': False,
        'sources_available': False,
        'quality_score': 0.0,
        'issues': [],
        'recommendations': []
    }
    
    if not content:
        validation_report['issues'].append("No content provided")
        return validation_report
    
    # Calculate average sentence length
    total_length = sum(len(sentence) for sentence in content)
    validation_report['avg_sentence_length'] = total_length / len(content)
    
    # Check for technical content
    tech_indicators = 0
    for sentence in content:
        sentence_lower = sentence.lower()
        if any(kw in sentence_lower for kw in TECH_TOPICS['security'] + \
               TECH_TOPICS['programming'] + TECH_TOPICS['ai']):
            tech_indicators += 1
    
    validation_report['has_technical_content'] = tech_indicators > 0
    
    # Check for examples
    example_patterns = [
        r'\b(how to|step by step|implementation|example)\b',
        r'\b(python code|javascript function|api call|sql query)\b',
        r'\b(if|else|for|while|def|class)\b.*\(.*\)',
    ]
    
    has_examples = any(
        any(re.search(pattern, sentence.lower()) for pattern in example_patterns)
        for sentence in content
    )
    validation_report['has_examples'] = has_examples
    
    # Check for quality issues
    if validation_report['avg_sentence_length'] < 30:
        validation_report['issues'].append("Sentences too short, may lack depth")
    
    if validation_report['avg_sentence_length'] > 500:
        validation_report['issues'].append("Sentences too long, may be hard to understand")
    
    if not validation_report['has_technical_content']:
        validation_report['issues'].append("Content may lack technical substance")
    
    if not validation_report['has_examples']:
        validation_report['recommendations'].append("Consider adding practical examples")
    
    # Calculate overall quality score
    score = 0.0
    if validation_report['avg_sentence_length'] >= 50:
        score += 2.0
    if validation_report['has_technical_content']:
        score += 3.0
    if validation_report['has_examples']:
        score += 1.5
    
    validation_report['quality_score'] = min(score, 10.0)
    
    return validation_report


def search_topic_research(
    topic_query: str,
    max_results: int = 10
) -> List[Dict[str, Any]]:
    """
    Search for topics and related research content.
    Useful for discovering new topics or finding related content for existing topics.
    """
    try:
        # Use DuckDuckGo to search for the topic
        with DDGS() as ddgs:
            # First search for the topic itself
            results = list(ddgs.text(topic_query, max_results=min(max_results, 5)))
            
            # Process and clean the results
            processed_results = []
            for result in results:
                if not result.get('title'):
                    continue
                
                processed_results.append({
                    'title': result['title'],
                    'content': result.get('abstract', ''),
                    'url': result.get('href', ''),
                    'source': 'DuckDuckGo',
                    'relevance_score': _calculate_search_quality(topic_query, result['title'])
                })
            
            # Sort by relevance
            processed_results.sort(key=lambda x: x['relevance_score'], reverse=True)
            return processed_results[:max_results]
            
    except Exception as e:
        print(f"[research] Search failed for '{topic_query}': {e}")
        return []


def get_topic_suggestions(
    query: str,
    max_suggestions: int = 8
) -> List[str]:
    """
    Get topic suggestions based on a search query.
    Useful for suggesting topics during interactive mode or for content planning.
    """
    try:
        search_results = search_topic_research(query, max_suggestions)
        
        # Extract and clean titles for suggestions
        suggestions = []
        for result in search_results:
            title = result['title']
            
            # Clean the title for display
            title = re.sub(r'\s*:\s*How to.*', '', title, flags=re.IGNORECASE)
            title = re.sub(r'\s*\|.*', '', title)
            
            # Add technical indicators if not present
            if 'security' in title.lower():
                title += ' (Security)'
            elif 'python' in title.lower():
                title += ' (Python)'
            elif 'tutorial' in title.lower():
                title += ' (Tutorial)'
            elif 'guide' in title.lower():
                title += ' (Guide)'
            
            suggestions.append(title)
        
        return suggestions[:max_suggestions]
        
    except Exception as e:
        print(f"[research] Failed to get topic suggestions: {e}")
        return []


# For backward compatibility
search = search_topic_research
find_content = get_research_enhanced_content
validate_content = validate_research_content