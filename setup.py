from setuptools import setup, find_packages

setup(
    name='queuectl',
    version='0.1.0',
    description='A lightweight distributed job queue system built on SQLite',
    author='Your Name',
    python_requires='>=3.8',
    packages=find_packages(),
    install_requires=[
        'click>=8.0.0',
        'tabulate>=0.9.0',
    ],
    entry_points={
        'console_scripts': [
            'queuectl=queuectl.cli:cli',
        ],
    },
    classifiers=[
        'Development Status :: 3 - Alpha',
        'Intended Audience :: Developers',
        'License :: OSI Approved :: MIT License',
        'Programming Language :: Python :: 3.8',
        'Programming Language :: Python :: 3.9',
        'Programming Language :: Python :: 3.10',
        'Programming Language :: Python :: 3.11',
    ],
)
